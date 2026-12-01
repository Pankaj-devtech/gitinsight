"""Registry of live, in-memory per-session indexes.

Indexes hold source chunks, embeddings, BM25 and the code graph. They are intentionally
process-local and never persisted. On restart they are gone, so all sessions are invalidated
by the startup cleanup.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class SessionIndex:
    session_id: str
    repo_slug: str
    repo_owner: str
    repo_name: str
    repo_url: str
    repo_root: Path
    parsed: Any
    chunks: list[Any]
    vectors: Any
    vector_store: Any
    bm25: Any
    graph: Any
    graph_summary: Any
    file_map: dict[str, Any]
    stats: dict[str, Any]
    embedder: Any
    embedder_name: str
    embedding_dim: int
    warnings: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    health_cache: dict[str, Any] | None = None
    health_cached_at: float = 0.0


_lock = threading.RLock()
_indexes: dict[str, SessionIndex] = {}


def register(index: SessionIndex) -> None:
    with _lock:
        _indexes[index.session_id] = index


def get(session_id: str) -> SessionIndex | None:
    with _lock:
        return _indexes.get(session_id)


def require(session_id: str) -> SessionIndex:
    index = get(session_id)
    if index is None:
        from app.core.errors import ConflictError

        raise ConflictError(
            "The in-memory index for this session is no longer available "
            "(the backend may have restarted). Start a new analysis.",
            code="index_unavailable",
        )
    return index


def remove(session_id: str) -> SessionIndex | None:
    with _lock:
        return _indexes.pop(session_id, None)


def clear() -> int:
    with _lock:
        count = len(_indexes)
        _indexes.clear()
        return count


def active_ids() -> list[str]:
    with _lock:
        return list(_indexes.keys())


def count() -> int:
    with _lock:
        return len(_indexes)


def approximate_memory_bytes() -> int:
    """Rough estimate for metrics; vectors dominate."""
    total = 0
    with _lock:
        for index in _indexes.values():
            try:
                total += int(index.vectors.nbytes)  # numpy arrays
            except Exception:
                pass
            total += sum(len(c.content.encode("utf-8", "ignore")) for c in index.chunks)
    return total
