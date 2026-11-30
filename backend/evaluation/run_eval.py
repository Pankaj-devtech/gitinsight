"""Offline retrieval benchmark for the hybrid RAG pipeline.

The benchmark indexes a real code corpus (by default this repository's own ``backend/app`` package),
runs a fixed query set with known ground-truth files, and reports hit@k and MRR per retrieval mode:

* dense only (vector similarity)
* sparse only (BM25)
* hybrid RRF (dense + sparse)
* hybrid + lexical fallback reranker

It uses no network, no LLM and no external services. Results are deterministic for the hashing
embedding backend, which is what the free-tier deployment profile uses.

Usage (from ``backend``)::

    python evaluation/run_eval.py
    python evaluation/run_eval.py --corpus app --output ../docs/rag_eval_results.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings  # noqa: E402
from app.services.embeddings.base import build_embedding_service  # noqa: E402
from app.services.indexing.chunker import chunk_repository  # noqa: E402
from app.services.indexing.scanner import scan_repository  # noqa: E402
from app.services.parsing.registry import parse_repository  # noqa: E402
from app.services.retrieval.bm25 import BM25Index, build_documents  # noqa: E402
from app.services.retrieval.fusion import (  # noqa: E402
    LexicalReranker,
    reciprocal_rank_fusion,
)
from app.services.retrieval.pipeline import retrieve  # noqa: E402
from app.services.vectorstore.base import build_vector_index  # noqa: E402

MODES = ("dense", "sparse", "hybrid", "hybrid_lexical_rerank")
K_VALUES = (1, 5, 8)


def _file_rank(ranking: list[tuple[int, float]], chunks, expected: set[str]) -> int | None:
    """Return the 1-based rank of the first chunk whose file is in ``expected``."""
    for rank, (index, _score) in enumerate(ranking, start=1):
        if chunks[index].file_path in expected:
            return rank
    return None


def _metrics(ranks: list[int | None]) -> dict:
    result: dict[str, float] = {}
    for k in K_VALUES:
        hits = sum(1 for rank in ranks if rank is not None and rank <= k)
        result[f"hit@{k}"] = round(hits / len(ranks), 4)
    reciprocal = [1.0 / rank for rank in ranks if rank is not None]
    result["mrr"] = round(statistics.mean(reciprocal) if reciprocal else 0.0, 4)
    result["misses"] = sum(1 for rank in ranks if rank is None)
    return result


def _dedupe_files(ranking: list[tuple[int, float]], chunks, limit: int = 5) -> list[str]:
    seen: list[str] = []
    for index, _ in ranking:
        path = chunks[index].file_path
        if path not in seen:
            seen.append(path)
        if len(seen) >= limit:
            break
    return seen


def build_report(corpus: Path, queries_path: Path) -> dict:
    """Index ``corpus`` and score every configured retrieval mode."""
    settings = get_settings()
    queries = json.loads(queries_path.read_text(encoding="utf-8"))["queries"]

    started = time.perf_counter()
    scan = scan_repository(
        corpus,
        max_files=settings.max_indexable_files,
        max_file_size_bytes=settings.max_file_size_kb * 1024,
        max_total_bytes=settings.max_total_index_bytes,
    )
    parsed = parse_repository(scan.files, max_file_bytes=settings.max_file_size_kb * 1024)
    chunks, truncated = chunk_repository(
        "evaluation", parsed, max_chars=settings.embedding_max_chars
    )
    embedding_service = build_embedding_service()
    vectors = embedding_service.embed([chunk.embed_text for chunk in chunks])
    vector_store, vector_warnings = build_vector_index("evaluation", chunks, vectors)
    bm25 = BM25Index(build_documents(chunks))
    index = type(
        "EvalIndex", (), {"chunks": chunks, "vector_store": vector_store, "bm25": bm25}
    )()
    index_ms = round((time.perf_counter() - started) * 1000, 1)

    ranks: dict[str, list[int | None]] = {mode: [] for mode in MODES}
    details: list[dict] = []
    reranker = LexicalReranker()
    retrieval_latencies: list[float] = []
    citation_hits = 0

    for item in queries:
        question = item["query"]
        expected = set(item["expected"])
        query_started = time.perf_counter()
        dense = vector_store.search(
            embedding_service.embedder.embed_one(question), settings.dense_top_k
        )
        sparse = bm25.search(question, settings.sparse_top_k)
        fused = reciprocal_rank_fusion(
            [dense, sparse], k=settings.rrf_k, limit=settings.final_top_k * 4
        )
        reranked = reranker.rerank(
            question, chunks, fused, settings.final_top_k * 2
        )
        outcome = retrieve(index, question, embedding_service.embedder)
        retrieval_latencies.append((time.perf_counter() - query_started) * 1000)

        rankings = {
            "dense": dense,
            "sparse": sparse,
            "hybrid": fused,
            "hybrid_lexical_rerank": reranked,
        }
        query_ranks = {}
        for mode, ranking in rankings.items():
            rank = _file_rank(ranking[: settings.final_top_k], chunks, expected)
            ranks[mode].append(rank)
            query_ranks[mode] = rank

        citation_files = {citation.file_path for citation in outcome.context.citations}
        if citation_files & expected:
            citation_hits += 1

        details.append(
            {
                "id": item["id"],
                "query": question,
                "expected": sorted(expected),
                "ranks": query_ranks,
                "hybrid_top_files": _dedupe_files(fused, chunks),
                "citation_files": sorted(citation_files),
            }
        )

    summary = {mode: _metrics(ranks[mode]) for mode in MODES}
    summary["hybrid_citation_accuracy"] = round(citation_hits / len(queries), 4)

    report = {
        "corpus": {
            "path": str(corpus.relative_to(BACKEND_ROOT.parent))
            if corpus.is_relative_to(BACKEND_ROOT.parent)
            else str(corpus),
            "files": len(scan.files),
            "chunks": len(chunks),
            "chunk_truncated": truncated,
            "languages": scan.languages,
        },
        "config": {
            "embedding_backend": embedding_service.embedder.name,
            "embedding_dim": embedding_service.embedder.dim,
            "vector_store": vector_store.backend,
            "dense_top_k": settings.dense_top_k,
            "sparse_top_k": settings.sparse_top_k,
            "final_top_k": settings.final_top_k,
            "rrf_k": settings.rrf_k,
            "rerank_enabled": settings.rerank_enabled,
            "warnings": vector_warnings + embedding_service.warnings,
        },
        "queries": len(queries),
        "index_ms": index_ms,
        "mean_retrieval_ms": round(statistics.mean(retrieval_latencies), 2),
        "summary": summary,
        "details": details,
    }
    return report


def print_report(report: dict) -> None:
    summary = report["summary"]
    print(
        f"Indexed {report['corpus']['files']} files -> {report['corpus']['chunks']} chunks "
        f"in {report['index_ms']} ms"
    )
    print(
        f"Embeddings: {report['config']['embedding_backend']} "
        f"({report['config']['embedding_dim']}d)"
    )
    print(f"Queries: {report['queries']}\n")
    header = f"{'mode':<26}" + "".join(f"{f'hit@{k}':>8}" for k in K_VALUES) + f"{'MRR':>8}{'miss':>6}"
    print(header)
    print("-" * len(header))
    for mode in MODES:
        row = summary[mode]
        print(
            f"{mode:<26}"
            + "".join(f"{row[f'hit@{k}']:>8.3f}" for k in K_VALUES)
            + f"{row['mrr']:>8.3f}{row['misses']:>6}"
        )
    print(f"\nHybrid citation accuracy: {summary['hybrid_citation_accuracy']:.3f}")
    print(f"Mean retrieval latency: {report['mean_retrieval_ms']} ms")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default=str(BACKEND_ROOT / "app"), help="Corpus directory")
    parser.add_argument(
        "--queries",
        default=str(Path(__file__).with_name("queries.json")),
        help="Query/ground-truth JSON file",
    )
    parser.add_argument("--output", help="Optional path for the JSON result document")
    args = parser.parse_args()

    corpus = Path(args.corpus)
    if not corpus.is_absolute():
        corpus = (BACKEND_ROOT / corpus).resolve()
    report = build_report(corpus, Path(args.queries))
    print_report(report)

    if args.output:
        destination = Path(args.output)
        if not destination.is_absolute():
            destination = (Path.cwd() / destination).resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
