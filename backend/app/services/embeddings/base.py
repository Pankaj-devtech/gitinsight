"""Embedding providers.

The default is a local Sentence Transformers model (no API, no billing). A deterministic
feature-hashing embedder is available for CI and memory-constrained free hosts; it is real
lexical/subword vectorisation, not random data, and is always labelled in API responses.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
from collections import Counter

import numpy as np

from app.config import get_settings

logger = logging.getLogger("gitinsight.embeddings")

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?")
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


class Embedder:
    name = "base"
    dim = 0

    def embed(self, texts: list[str]) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError

    def embed_one(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


def tokenize_for_embedding(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        parts = [raw.lower()]
        parts.extend(part.lower() for part in _CAMEL_RE.split(raw) if part)
        parts.extend(part for part in raw.lower().split("_") if part)
        tokens.extend(parts)
    return tokens


class HashingEmbedder(Embedder):
    """Stable signed feature hashing over identifier/subword/char-ngram features.

    Deterministic across processes (BLAKE2b), L2-normalised, no model download.
    """

    name = "hashing"

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def _feature_index(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        index = value % self.dim
        sign = 1.0 if (value >> 63) & 1 else -1.0
        return index, sign

    def embed_one(self, text: str) -> np.ndarray:
        vector = np.zeros(self.dim, dtype=np.float32)
        tokens = tokenize_for_embedding(text)
        counts = Counter(tokens)
        for token, count in counts.items():
            weight = 1.0 + math.log(count)
            index, sign = self._feature_index(f"tok:{token}")
            vector[index] += sign * weight
            # Subword features improve matching of long identifiers.
            if len(token) >= 5:
                for gram in (token[:4], token[-4:]):
                    g_index, g_sign = self._feature_index(f"sub:{gram}")
                    vector[g_index] += g_sign * weight * 0.35
        for left, right in zip(tokens, tokens[1:]):
            b_index, b_sign = self._feature_index(f"bi:{left}::{right}")
            vector[b_index] += b_sign * 0.5
        norm = float(np.linalg.norm(vector))
        if norm > 0:
            vector /= norm
        return vector

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.vstack([self.embed_one(text) for text in texts])


class SentenceTransformerEmbedder(Embedder):
    name = "sentence_transformers"

    def __init__(self, model_name: str, batch_size: int, dim_hint: int) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self.dim = dim_hint
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                logger.info("loading embedding model %s", self.model_name)
                self._model = SentenceTransformer(self.model_name)
                actual = int(self._model.get_sentence_embedding_dimension())
                if actual > 0:
                    self.dim = actual
            return self._model

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        model = self._load()
        with self._lock:
            vectors = model.encode(
                texts,
                batch_size=self.batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
                convert_to_numpy=True,
            )
        return np.asarray(vectors, dtype=np.float32)


class EmbeddingService:
    """Wraps a primary embedder with optional fallback for the `auto` backend."""

    def __init__(
        self,
        primary: Embedder,
        *,
        fallback: Embedder | None = None,
        warnings: list[str] | None = None,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self.warnings = list(warnings or [])
        self._lock = threading.Lock()

    @property
    def embedder(self) -> Embedder:
        return self._primary

    @property
    def name(self) -> str:
        return self._primary.name

    @property
    def dim(self) -> int:
        return self._primary.dim

    def embed(self, texts: list[str]) -> np.ndarray:
        try:
            return self._primary.embed(texts)
        except Exception as exc:
            if self._fallback is None:
                raise
            message = (
                f"Embedding backend '{self._primary.name}' failed ({type(exc).__name__}); "
                f"fell back to '{self._fallback.name}'. Retrieval quality may be lower."
            )
            logger.warning(message)
            with self._lock:
                if self._primary is not self._fallback:
                    self.warnings.append(message)
                    self._primary = self._fallback
            return self._primary.embed(texts)


def _sentence_transformers_importable() -> bool:
    try:
        import sentence_transformers  # noqa: F401

        return True
    except Exception:
        return False


def build_embedding_service() -> EmbeddingService:
    settings = get_settings()
    warnings: list[str] = []
    backend = settings.embedding_backend
    if backend == "auto":
        backend = "sentence_transformers" if _sentence_transformers_importable() else "hashing"
        if backend == "hashing":
            warnings.append(
                "sentence-transformers is not installed; using the deterministic hashing embedder."
            )

    if backend == "sentence_transformers":
        primary: Embedder = SentenceTransformerEmbedder(
            settings.embedding_model, settings.embedding_batch_size, settings.embedding_dim
        )
        fallback = (
            HashingEmbedder(settings.embedding_dim)
            if settings.embedding_backend == "auto"
            else None
        )
        return EmbeddingService(primary, fallback=fallback, warnings=warnings)

    return EmbeddingService(HashingEmbedder(settings.embedding_dim), warnings=warnings)
