"""Rank fusion (Reciprocal Rank Fusion) and reranking."""

from __future__ import annotations

import logging
from typing import Protocol

from app.config import get_settings

logger = logging.getLogger("gitinsight.retrieval")


def reciprocal_rank_fusion(
    ranked_lists: list[list[tuple[int, float]]],
    *,
    k: int = 60,
    limit: int = 20,
) -> list[tuple[int, float]]:
    """Fuse ranked result lists. Deterministic: ties break by document index."""
    scores: dict[int, float] = {}
    for ranked in ranked_lists:
        for rank, (index, _score) in enumerate(ranked, start=1):
            scores[index] = scores.get(index, 0.0) + 1.0 / (k + rank)
    fused = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return fused[:limit]


class Reranker(Protocol):
    name: str

    def rerank(self, query: str, chunks, candidates: list[tuple[int, float]], top_k: int) -> list[tuple[int, float]]: ...


class NoopReranker:
    name = "none"

    def rerank(self, query: str, chunks, candidates: list[tuple[int, float]], top_k: int) -> list[tuple[int, float]]:
        return candidates[:top_k]


class CrossEncoderReranker:
    name = "cross_encoder"

    def __init__(self, model_name: str, batch_size: int = 16) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self._model = None
        self._lock = None

    def _load(self):
        import threading

        if self._lock is None:
            self._lock = threading.Lock()
        with self._lock:
            if self._model is None:
                from sentence_transformers import CrossEncoder

                logger.info("loading reranker %s", self.model_name)
                self._model = CrossEncoder(self.model_name)
            return self._model

    def rerank(self, query: str, chunks, candidates: list[tuple[int, float]], top_k: int) -> list[tuple[int, float]]:
        if not candidates:
            return []
        model = self._load()
        pairs = [(query, chunks[index].content[:2000]) for index, _ in candidates]
        scores = model.predict(pairs, batch_size=self.batch_size, show_progress_bar=False)
        reranked = [
            (index, float(score))
            for (index, _), score in zip(candidates, scores, strict=False)
        ]
        reranked.sort(key=lambda item: (-item[1], item[0]))
        return reranked[:top_k]


class LexicalReranker:
    """Cheap fallback reranker used when the cross-encoder model is unavailable.

    It is not a cross-encoder: it re-scores candidates by token overlap with the query and is
    explicitly labelled as a heuristic fallback.
    """

    name = "lexical_fallback"

    def rerank(self, query: str, chunks, candidates: list[tuple[int, float]], top_k: int) -> list[tuple[int, float]]:
        from app.services.retrieval.bm25 import tokenize_code

        query_terms = set(tokenize_code(query))
        if not query_terms:
            return candidates[:top_k]
        rescored = []
        for index, base_score in candidates:
            chunk = chunks[index]
            text = f"{chunk.file_path} {chunk.qualname} {chunk.symbol} {chunk.content}"
            terms = set(tokenize_code(text))
            overlap = len(query_terms & terms) / len(query_terms)
            rescored.append((index, base_score + 0.5 * overlap))
        rescored.sort(key=lambda item: (-item[1], item[0]))
        return rescored[:top_k]


def build_reranker() -> tuple[Reranker, list[str]]:
    settings = get_settings()
    if not settings.rerank_enabled:
        return NoopReranker(), []
    try:
        from sentence_transformers import CrossEncoder  # noqa: F401

        return CrossEncoderReranker(settings.rerank_model), []
    except Exception:
        return (
            LexicalReranker(),
            ["Cross-encoder reranking requested but sentence-transformers is unavailable; "
             "using a lexical overlap reranker instead."],
        )
