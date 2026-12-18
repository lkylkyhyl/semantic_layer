"""Build AutoSchemaKG knowledge graph + induced concept schema for DABstep.

Calls unmodified `external/AutoSchemaKG/atlas_rag` end-to-end:
  1. run_extraction()
  2. convert_json_to_csv()
  3. generate_concept_csv_temp()
  4. create_concept_csv()
  5. convert_to_graphml()

Provenance & cost-accounting guarantees (2026-12-02 r2):
- Computes corpus SHA-256 and binds `stage1_2_meta.json` to `model`, `corpus_sha256`,
  `chunk_size`, `chunk_overlap`, `max_workers`, AND actual SHA-256 of Stage 1-2 cache
  artifacts (`kg_extraction/*.json` + `triples_csv/*`).
- `--skip-extraction` validates ALL metadata + artifact hashes (rejects tampered CSVs
  or changed chunk parameters unless `--force-skip-extraction` is passed).
- Full build refuses to silently reuse an existing `kg_extraction/` cache unless
  `--clean-store` is passed, guaranteeing `complete=True` only on verified provenance.
- Records `max_workers`, `finish_reasons`, `truncated_calls`, `wall_clock_s`, and
  `cumulative_llm_seconds` cleanly.

Run with `python -X utf8 -u -m dabstep_eval.build_autoschemakg` on Windows.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

import networkx as nx
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dabstep_eval.llm import SSHTunnel


def prepare_autoschemakg_corpus(inputs_dir: Path) -> tuple[Path, str]:
    """Convert DABstep markdown docs into AutoSchemaKG JSON document records."""
    inputs_dir.mkdir(parents=True, exist_ok=True)
    ctx_dir = ROOT / "data" / "dabstep" / "context"
    records: list[dict[str, Any]] = []

    manual_path = ctx_dir / "manual.md"
    readme_path = ctx_dir / "payments-readme.md"
    for req in (manual_path, readme_path):
        if not req.is_file():
            raise FileNotFoundError(f"Required DABstep doc missing: {req}")

    manual_text = manual_path.read_text(encoding="utf-8")
    sections = re.split(r"(?m)^(?=##\s+)", manual_text.strip())
    for idx, sec in enumerate(sections, start=1):
        sec_clean = sec.strip()
        if not sec_clean:
            continue
        first_line = sec_clean.splitlines()[0].strip("# ").strip()
        records.append(
            {
                "id": f"manual_sec_{idx:02d}",
                "text": sec_clean,
                "metadata": {"lang": "en", "source": "manual.md", "section": first_line},
            }
        )

    readme_text = readme_path.read_text(encoding="utf-8").strip()
    if readme_text:
        records.append(
            {
                "id": "payments_readme_01",
                "text": readme_text,
                "metadata": {"lang": "en", "source": "payments-readme.md", "section": "payments.csv columns"},
            }
        )

    out_json = inputs_dir / "dabstep_docs.json"
    serialized = json.dumps(records, ensure_ascii=False, indent=2)
    out_json.write_text(serialized, encoding="utf-8")
    corpus_sha = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return out_json, corpus_sha


def _new_usage_bucket() -> dict[str, Any]:
    return {
        "calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "errors": 0,
        "truncated_calls": 0,
        "finish_reasons": {},
        "cumulative_llm_seconds": 0.0,
    }


def _stage1_2_artifacts_sha256(store_dir: Path) -> str:
    """Compute canonical content hash over Stage 1-2 cache artifacts (`kg_extraction` + core `triples_csv`)."""
    h = hashlib.sha256()
    targets: list[Path] = []
    kg_dir = store_dir / "kg_extraction"
    if kg_dir.is_dir():
        targets.extend(sorted(kg_dir.glob("*.json")))
    triples_dir = store_dir / "triples_csv"
    if triples_dir.is_dir():
        for name in (
            "missing_concepts_dabstep_docs_from_json.csv",
            "triple_edges_dabstep_docs_from_json_without_emb.csv",
            "triple_nodes_dabstep_docs_from_json_without_emb.csv",
            "text_edges_dabstep_docs_from_json.csv",
            "text_nodes_dabstep_docs_from_json.csv",
        ):
            p = triples_dir / name
            if p.is_file():
                targets.append(p)
    for p in targets:
        rel = p.relative_to(store_dir).as_posix()
        data = p.read_bytes()
        h.update(f"{rel}:{len(data)}:".encode("utf-8"))
        h.update(data)
    return h.hexdigest()


def _inspect_stage1_cache(store_dir: Path) -> dict[str, Any]:
    kg_dir = store_dir / "kg_extraction"
    files = sorted(kg_dir.glob("*.json")) if kg_dir.is_dir() else []
    chunks = 0
    out_chars = 0
    stages_per_chunk = 0
    for p in files:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                r = json.loads(line)
                chunks += 1
                stage_keys = [k for k in r if k.endswith("_output")]
                stages_per_chunk = max(stages_per_chunk, len(stage_keys))
                out_chars += sum(len(str(r.get(k, ""))) for k in stage_keys)
    return {
        "extraction_files": [p.name for p in files],
        "chunks": chunks,
        "stages_per_chunk": stages_per_chunk,
        "inferred_calls": chunks * stages_per_chunk,
        "output_chars": out_chars,
        "artifacts_sha256": _stage1_2_artifacts_sha256(store_dir),
    }


def _merge_stage_costs(
    stage1_meta: dict[str, Any] | None,
    stage3_5_wall_s: float,
    stage3_5_usage: dict[str, Any],
) -> dict[str, Any]:
    """Merge Stage 1-2 and Stage 3-5 costs when Stage 1-2 provenance & telemetry are complete."""
    if stage1_meta and stage1_meta.get("recorded") and isinstance(stage1_meta.get("llm_usage"), dict):
        s1u = stage1_meta["llm_usage"]
        return {
            "complete": True,
            "calls": int(s1u["calls"]) + int(stage3_5_usage["calls"]),
            "prompt_tokens": int(s1u["prompt_tokens"]) + int(stage3_5_usage["prompt_tokens"]),
            "completion_tokens": int(s1u["completion_tokens"]) + int(stage3_5_usage["completion_tokens"]),
            "total_tokens": int(s1u["total_tokens"]) + int(stage3_5_usage["total_tokens"]),
            "errors": int(s1u["errors"]) + int(stage3_5_usage["errors"]),
            "truncated_calls": int(s1u["truncated_calls"]) + int(stage3_5_usage["truncated_calls"]),
            "wall_clock_s": round(float(stage1_meta["wall_clock_s"]) + float(stage3_5_wall_s), 2),
            "cumulative_llm_seconds": round(
                float(s1u["cumulative_llm_seconds"]) + float(stage3_5_usage["cumulative_llm_seconds"]), 2
            ),
        }
    return {
        "complete": False,
        "note": "Stage 1-2 tokens/time unavailable; see stage1_2.cache_audit and stage3_5 separately.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build AutoSchemaKG graph for DABstep")
    parser.add_argument("--model", default="qwen3.8-27b-fp8")
    parser.add_argument("--model-revision", default="unverified_remote_endpoint")
    parser.add_argument("--local-port", type=int, default=18183)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--max-workers", type=int, default=4)
    parser.add_argument("--chunk-size", type=int, default=2500)
    parser.add_argument("--chunk-overlap", type=int, default=200)
    parser.add_argument("--inputs-dir", default=str(ROOT / "runs" / "dabstep_autoschemakg_inputs"))
    parser.add_argument("--store-dir", default=str(ROOT / "runs" / "dabstep_autoschemakg_store"))
    parser.add_argument(
        "--clean-store",
        action="store_true",
        help="Clean existing Stage 1-5 outputs in store-dir before a fresh full build.",
    )
    parser.add_argument(
        "--skip-extraction",
        action="store_true",
        help="Resume from Stage 3 (concepts->graphml) after verifying existing triples_csv and Stage 1-2 provenance.",
    )
    parser.add_argument(
        "--force-skip-extraction",
        action="store_true",
        help="Allow --skip-extraction even when legacy Stage 1 cache lacks stage1_2_meta.json.",
    )
    args = parser.parse_args()

    inputs_dir = Path(args.inputs_dir)
    store_dir = Path(args.store_dir)
    store_dir.mkdir(parents=True, exist_ok=True)
    corpus_path, corpus_sha = prepare_autoschemakg_corpus(inputs_dir)
    corpus_records = json.loads(corpus_path.read_text(encoding="utf-8"))
    print(f"[AutoSchemaKG] Prepared {len(corpus_records)} records (sha256={corpus_sha[:12]}) -> {corpus_path}", flush=True)

    stage1_meta_path = store_dir / "stage1_2_meta.json"
    stage1_meta: dict[str, Any] | None = None

    if args.skip_extraction:
        triples_csv = store_dir / "triples_csv" / "missing_concepts_dabstep_docs_from_json.csv"
        if not triples_csv.is_file():
            raise RuntimeError(f"--skip-extraction requested but missing {triples_csv}")
        if stage1_meta_path.is_file():
            stage1_meta = json.loads(stage1_meta_path.read_text(encoding="utf-8"))
            actual_art_sha = _stage1_2_artifacts_sha256(store_dir)
            mismatches = []
            if stage1_meta.get("corpus_sha256") != corpus_sha:
                mismatches.append(f"corpus_sha256 ({str(stage1_meta.get('corpus_sha256'))[:12]} != {corpus_sha[:12]})")
            if stage1_meta.get("model") != args.model:
                mismatches.append(f"model ({stage1_meta.get('model')} != {args.model})")
            if stage1_meta.get("model_revision") != args.model_revision:
                mismatches.append(
                    f"model_revision ({stage1_meta.get('model_revision')} != {args.model_revision})"
                )
            if stage1_meta.get("max_workers") != int(args.max_workers):
                mismatches.append(f"max_workers ({stage1_meta.get('max_workers')} != {args.max_workers})")
            if stage1_meta.get("chunk_size") != args.chunk_size or stage1_meta.get("chunk_overlap") != args.chunk_overlap:
                mismatches.append(
                    f"chunk_params ({stage1_meta.get('chunk_size')}/{stage1_meta.get('chunk_overlap')} "
                    f"!= {args.chunk_size}/{args.chunk_overlap})"
                )
            if stage1_meta.get("artifacts_sha256") != actual_art_sha:
                mismatches.append(
                    f"artifacts_sha256 ({str(stage1_meta.get('artifacts_sha256'))[:12]} != {actual_art_sha[:12]})"
                )
            if mismatches:
                raise RuntimeError("Stage 1-2 cache metadata mismatch: " + "; ".join(mismatches))
        elif not args.force_skip_extraction:
            raise RuntimeError(
                f"--skip-extraction requested but {stage1_meta_path} is missing (cannot verify Stage 1 provenance). "
                "Re-run full extraction or pass --force-skip-extraction explicitly."
            )
    else:
        existing_kg = list((store_dir / "kg_extraction").glob("*.json")) if (store_dir / "kg_extraction").is_dir() else []
        if existing_kg and not args.clean_store:
            raise RuntimeError(
                f"Refusing full extraction into populated {store_dir / 'kg_extraction'} without --clean-store "
                "(prevents silently reusing cached extraction while reporting complete=True)."
            )
        if args.clean_store:
            for sub in ("kg_extraction", "triples_csv", "concepts", "kg_graphml"):
                sp = store_dir / sub
                if sp.exists():
                    shutil.rmtree(sp)
            if stage1_meta_path.exists():
                stage1_meta_path.unlink()

    askg_dir = str(ROOT / "external" / "AutoSchemaKG")
    if askg_dir not in sys.path:
        sys.path.insert(0, askg_dir)

    from atlas_rag.kg_construction.triple_config import ProcessingConfig  # type: ignore[import-not-found]
    from atlas_rag.kg_construction.triple_extraction import KnowledgeGraphExtractor  # type: ignore[import-not-found]
    from atlas_rag.llm_generator import LLMGenerator  # type: ignore[import-not-found]
    from atlas_rag.llm_generator.generation_config import GenerationConfig  # type: ignore[import-not-found]

    usage_lock = threading.Lock()
    active_bucket: dict[str, Any] = _new_usage_bucket()

    t0 = time.time()
    stage1_2_wall_s: float | None = None
    stage3_5_wall_s: float | None = None

    with SSHTunnel(local_port=args.local_port) as completions_url:
        base_url = completions_url.removesuffix("/chat/completions")
        client = OpenAI(base_url=base_url, api_key="local", timeout=args.timeout)
        orig_create = client.chat.completions.create

        def tracked_create(*c_args: Any, **c_kwargs: Any) -> Any:
            t_call = time.time()
            try:
                resp = orig_create(*c_args, **c_kwargs)
                dt = time.time() - t_call
                fr = "unknown"
                if getattr(resp, "choices", None):
                    fr = str(getattr(resp.choices[0], "finish_reason", "unknown"))
                with usage_lock:
                    active_bucket["calls"] += 1
                    active_bucket["cumulative_llm_seconds"] += dt
                    active_bucket["finish_reasons"][fr] = active_bucket["finish_reasons"].get(fr, 0) + 1
                    if fr == "length":
                        active_bucket["truncated_calls"] += 1
                    if getattr(resp, "usage", None) is not None:
                        pt = int(resp.usage.prompt_tokens or 0)
                        ct = int(resp.usage.completion_tokens or 0)
                        active_bucket["prompt_tokens"] += pt
                        active_bucket["completion_tokens"] += ct
                        active_bucket["total_tokens"] += pt + ct
                return resp
            except Exception:
                with usage_lock:
                    active_bucket["errors"] += 1
                raise

        client.chat.completions.create = tracked_create  # type: ignore[method-assign]

        gen_cfg = GenerationConfig(
            max_tokens=2048,
            temperature=0.0,
            timeout=args.timeout,
            chat_template_kwargs={"enable_thinking": False},
        )
        llm_gen = LLMGenerator(
            client,
            model_name=args.model,
            backend="vllm",
            max_workers=args.max_workers,
            default_config=gen_cfg,
        )
        proc_cfg = ProcessingConfig(
            model_path=args.model,
            data_directory=str(inputs_dir),
            filename_pattern="dabstep_docs",
            batch_size_triple=4,
            batch_size_concept=32,
            output_directory=str(store_dir),
            max_new_tokens=2048,
            max_workers=args.max_workers,
            remove_doc_spaces=True,
            include_concept=True,
            allow_empty=True,
            chunk_size=args.chunk_size,
            chunk_overlap=args.chunk_overlap,
        )
        extractor = KnowledgeGraphExtractor(model=llm_gen, config=proc_cfg)

        if not args.skip_extraction:
            t_s1 = time.time()
            print("[AutoSchemaKG] Stage 1/5: run_extraction()...", flush=True)
            extractor.run_extraction()
            print("[AutoSchemaKG] Stage 2/5: convert_json_to_csv()...", flush=True)
            extractor.convert_json_to_csv()
            stage1_2_wall_s = round(time.time() - t_s1, 2)
            cache_audit = _inspect_stage1_cache(store_dir)
            stage1_meta = {
                "recorded": True,
                "model": args.model,
                "model_revision": args.model_revision,
                "max_workers": int(args.max_workers),
                "corpus_sha256": corpus_sha,
                "chunk_size": args.chunk_size,
                "chunk_overlap": args.chunk_overlap,
                "artifacts_sha256": cache_audit["artifacts_sha256"],
                "wall_clock_s": stage1_2_wall_s,
                "llm_usage": {
                    k: round(v, 2) if isinstance(v, float) else v for k, v in active_bucket.items()
                },
                "cache_audit": cache_audit,
            }
            stage1_meta_path.write_text(json.dumps(stage1_meta, ensure_ascii=False, indent=2), encoding="utf-8")
            active_bucket = _new_usage_bucket()
        else:
            print("[AutoSchemaKG] Skipping Stage 1-2 (verified existing triples_csv & artifacts hash)...", flush=True)

        t_s3 = time.time()
        print("[AutoSchemaKG] Stage 3/5: generate_concept_csv_temp()...", flush=True)
        extractor.generate_concept_csv_temp(batch_size=32)
        print("[AutoSchemaKG] Stage 4/5: create_concept_csv()...", flush=True)
        extractor.create_concept_csv()
        print("[AutoSchemaKG] Stage 5/5: convert_to_graphml()...", flush=True)
        extractor.convert_to_graphml()
        stage3_5_wall_s = round(time.time() - t_s3, 2)

    stage3_5_usage = {k: round(v, 2) if isinstance(v, float) else v for k, v in active_bucket.items()}
    graphml_path = store_dir / "kg_graphml" / "dabstep_docs_graph.graphml"
    G = nx.read_graphml(str(graphml_path))
    node_types = Counter(str(d.get("type", "unknown")) for _, d in G.nodes(data=True))
    edge_types = Counter(str(d.get("type", d.get("relation", "unknown"))) for _, _, d in G.edges(data=True))

    if stage1_meta is None:
        stage1_meta = {
            "recorded": False,
            "note": "Legacy Stage 1-2 cache reused via --force-skip-extraction; Stage 1 token/time telemetry was not captured.",
            "cache_audit": _inspect_stage1_cache(store_dir),
        }

    total_usage = _merge_stage_costs(stage1_meta, stage3_5_wall_s, stage3_5_usage)

    report = {
        "method": "AutoSchemaKG",
        "model": args.model,
        "model_revision": args.model_revision,
        "max_workers": int(args.max_workers),
        "enable_thinking": False,
        "corpus_path": str(corpus_path),
        "corpus_sha256": corpus_sha,
        "corpus_records": len(corpus_records),
        "chunk_count_passages": int(node_types.get("passage", 0)),
        "graphml_path": str(graphml_path),
        "num_nodes": G.number_of_nodes(),
        "num_edges": G.number_of_edges(),
        "node_types": dict(node_types),
        "top_edge_types": dict(edge_types.most_common(15)),
        "stage1_2": stage1_meta,
        "stage3_5": {
            "max_workers": int(args.max_workers),
            "wall_clock_s": stage3_5_wall_s,
            "llm_usage": stage3_5_usage,
        },
        "total_cost_summary": total_usage,
        "run_wall_clock_s": round(time.time() - t0, 2),
    }
    report_path = store_dir / "build_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== AUTOSCHEMAKG BUILD REPORT ===", flush=True)
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
