"""Dense vector index backends.

Both backends are ephemeral: Chroma uses an in-memory client (no persistence directory) and the
numpy backend keeps normalised vectors in RAM. Nothing is written to permanent storage.
"""

from __future__ import annotations

import logging
import threading

import numpy as np

from app.config import get_settings

logger = logging.getLogger("gitinsight.vectorstore")


class VectorIndex:
    backend = "base"

    def search(self, vector: np.ndarray, k: int) -> list[tuple[int, float]]:
        raise NotImplementedError

    def close(self) -> None:
        return None


class NumpyVectorIndex(VectorIndex):
    backend = "numpy"

    def __init__(self, vectors: np.ndarray) -> None:
        matrix = np.asarray(vectors, dtype=np.float32)
        if matrix.size:
            norms = np.linalg.norm(matrix, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            matrix = matrix / norms
        self.matrix = matrix
        self._lock = threading.Lock()

    def search(self, vector: np.ndarray, k: int) -> list[tuple[int, float]]:
        if self.matrix.size == 0 or k <= 0:
            return []
        query = np.asarray(vector, dtype=np.float32).reshape(-1)
        if query.shape[0] != self.matrix.shape[1]:
            raise ValueError("Embedding dimension mismatch")
        norm = float(np.linalg.norm(query))
        if norm > 0:
            query = query / norm
        with self._lock:
            scores = self.matrix @ query
        k = min(k, scores.shape[0])
        order = np.argpartition(-scores, k - 1)[:k]
        order = order[np.argsort(-scores[order])]
        return [(int(index), float(scores[index])) for index in order]

    def close(self) -> None:
        self.matrix = np.zeros((0, 0), dtype=np.float32)


class ChromaVectorIndex(VectorIndex):
    backend = "chroma"

    def __init__(self, session_id: str, chunks, vectors: np.ndarray) -> None:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        self._client = chromadb.EphemeralClient(
            settings=ChromaSettings(anonymized_telemetry=False, allow_reset=False)
        )
        self._collection_name = f"gi_{session_id.replace('-', '')}"
        self._collection = self._client.create_collection(
            name=self._collection_name, metadata={"hnsw:space": "cosine"}
        )
        self._id_to_index = {chunk.id: index for index, chunk in enumerate(chunks)}
        batch = 256
        for start in range(0, len(chunks), batch):
            subset = chunks[start : start + batch]
            self._collection.add(
                ids=[chunk.id for chunk in subset],
                embeddings=vectors[start : start + batch].tolist(),
                documents=[chunk.content for chunk in subset],
                metadatas=[chunk.metadata() for chunk in subset],
            )

    def search(self, vector: np.ndarray, k: int) -> list[tuple[int, float]]:
        if k <= 0:
            return []
        result = self._collection.query(
            query_embeddings=[np.asarray(vector, dtype=np.float32).tolist()],
            n_results=k,
            include=["distances"],
        )
        ids = result.get("ids", [[]])[0]
        distances = result.get("distances", [[]])[0]
        matches: list[tuple[int, float]] = []
        for chunk_id, distance in zip(ids, distances, strict=False):
            index = self._id_to_index.get(chunk_id)
            if index is not None:
                matches.append((index, 1.0 - float(distance)))
        return matches

    def close(self) -> None:
        try:
            self._client.delete_collection(self._collection_name)
        except Exception:
            pass


def build_vector_index(
    session_id: str, chunks, vectors: np.ndarray
) -> tuple[VectorIndex, list[str]]:
    warnings: list[str] = []
    if not chunks:
        return NumpyVectorIndex(np.zeros((0, 0), dtype=np.float32)), warnings

    configured = get_settings().vector_store
    if configured in ("auto", "chroma"):
        try:
            index = ChromaVectorIndex(session_id, chunks, vectors)
            logger.info("using ChromaDB ephemeral index for %s chunks", len(chunks))
            return index, warnings
        except Exception as exc:
            if configured == "chroma":
                raise
            warnings.append(
                f"ChromaDB unavailable ({type(exc).__name__}); using the in-memory numpy index."
            )
            logger.warning("Chroma unavailable, falling back to numpy: %s", type(exc).__name__)

    return NumpyVectorIndex(vectors), warnings
