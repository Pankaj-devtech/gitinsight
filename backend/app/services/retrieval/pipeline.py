"""Retrieval orchestration: dense + BM25 → RRF → optional rerank → context assembly."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from functools import lru_cache

from app.config import get_settings
from app.services.embeddings.base import Embedder
from app.services.retrieval.fusion import Reranker, build_reranker, reciprocal_rank_fusion


@dataclass
class Citation:
    marker: str
    file_path: str
    symbol: str
    symbol_type: str
    qualname: str
    start_line: int
    end_line: int
    score: float
    preview: str


@dataclass
class ContextBundle:
    text: str
    citations: list[Citation] = field(default_factory=list)
    char_count: int = 0
    truncated: bool = False
    used_chunks: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class RetrievalOutcome:
    ranked: list[tuple[int, float]]
    context: ContextBundle
    mode: str
    dense_hits: int
    sparse_hits: int
    warnings: list[str] = field(default_factory=list)


@lru_cache(maxsize=1)
def _reranker() -> Reranker:
    reranker, warnings = build_reranker()
    if warnings:
        reranker._warnings = warnings  # type: ignore[attr-defined]
    return reranker


def reranker_warnings() -> list[str]:
    return list(getattr(_reranker(), "_warnings", []))


def assemble_context(
    chunks,
    ranked: list[tuple[int, float]],
    *,
    max_chars: int,
    max_chunks: int,
    max_per_file: int = 4,
) -> ContextBundle:
    selected: list[tuple[int, float]] = []
    seen_content: set[str] = set()
    per_file: dict[str, int] = {}
    for index, score in ranked:
        if len(selected) >= max_chunks:
            break
        if index < 0 or index >= len(chunks):
            continue
        chunk = chunks[index]
        if per_file.get(chunk.file_path, 0) >= max_per_file:
            continue
        digest = hashlib.sha1(
            chunk.content.encode("utf-8", "ignore"), usedforsecurity=False
        ).hexdigest()
        if digest in seen_content:
            continue
        seen_content.add(digest)
        per_file[chunk.file_path] = per_file.get(chunk.file_path, 0) + 1
        selected.append((index, score))

    blocks: list[str] = []
    citations: list[Citation] = []
    used: list[int] = []
    total = 0
    truncated = False

    for index, score in selected:
        chunk = chunks[index]
        marker = f"C{len(citations) + 1}"
        imports = ", ".join(chunk.imports[:8]) if getattr(chunk, "imports", None) else ""
        header = (
            f"[{marker}] {chunk.file_path}:{chunk.start_line}-{chunk.end_line} "
            f"({chunk.symbol_type} {chunk.qualname or chunk.symbol})"
        )
        if imports:
            header += f" | imports: {imports}"
        body = chunk.content
        block = f"{header}\n{body}"
        if total + len(block) + 2 > max_chars:
            remaining = max_chars - total - len(header) - 40
            if remaining > 120:
                block = f"{header}\n{body[:remaining]}\n[... truncated ...]"
                truncated = True
            else:
                truncated = True
                break
        blocks.append(block)
        total += len(block) + 2
        used.append(index)
        citations.append(
            Citation(
                marker=marker,
                file_path=chunk.file_path,
                symbol=chunk.symbol,
                symbol_type=chunk.symbol_type,
                qualname=chunk.qualname,
                start_line=chunk.start_line,
                end_line=chunk.end_line,
                score=round(float(score), 6),
                preview=chunk.content[:600],
            )
        )

    text = "\n\n".join(blocks)
    return ContextBundle(
        text=text,
        citations=citations,
        char_count=len(text),
        truncated=truncated,
        used_chunks=used,
    )


def retrieve(
    session_index,
    query: str,
    embedder: Embedder,
    *,
    reranker: Reranker | None = None,
) -> RetrievalOutcome:
    settings = get_settings()
    warnings: list[str] = []
    dense = session_index.vector_store.search(embedder.embed_one(query), settings.dense_top_k)
    sparse = session_index.bm25.search(query, settings.sparse_top_k)

    if not dense and not sparse:
        return RetrievalOutcome(
            ranked=[],
            context=ContextBundle(text="", warnings=["No matching code context was found."]),
            mode="none",
            dense_hits=0,
            sparse_hits=0,
            warnings=["No matching code context was found."],
        )

    fused = reciprocal_rank_fusion(
        [dense, sparse], k=settings.rrf_k, limit=max(settings.final_top_k * 4, 24)
    )
    ranked = fused
    mode = "hybrid"
    if settings.rerank_enabled:
        active = reranker or _reranker()
        try:
            ranked = active.rerank(query, session_index.chunks, fused, settings.final_top_k * 2)
            mode = "hybrid+rerank" if active.name == "cross_encoder" else "hybrid+lexical_rerank"
        except Exception as exc:
            warnings.append(
                f"Reranking failed ({type(exc).__name__}); using fused ranking."
            )
            ranked = fused
    else:
        ranked = fused

    context = assemble_context(
        session_index.chunks,
        ranked,
        max_chars=settings.max_context_chars,
        max_chunks=settings.final_top_k,
    )
    warnings.extend(context.warnings)
    return RetrievalOutcome(
        ranked=ranked[: settings.final_top_k],
        context=context,
        mode=mode,
        dense_hits=len(dense),
        sparse_hits=len(sparse),
        warnings=warnings,
    )
