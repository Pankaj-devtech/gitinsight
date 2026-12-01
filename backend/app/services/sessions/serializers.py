"""Session response serialization.

Only metadata is returned. Workspace paths are server-side and never exposed.
"""

from __future__ import annotations

from app.db.base import iso
from app.db.models import RepoSession
from app.services.sessions import manager


def repository_payload(row: RepoSession) -> dict:
    return {
        "owner": row.repo_owner,
        "name": row.repo_name,
        "slug": f"{row.repo_owner}/{row.repo_name}",
        "url": row.repo_url,
        "branch": row.branch,
        "commit_sha": row.commit_sha,
    }


def session_payload(row: RepoSession, *, live: dict | None = None) -> dict:
    stats = dict(row.stats or {})
    if live:
        stats.update(live)
    return {
        "id": row.id,
        "repository": repository_payload(row),
        "status": row.status,
        "progress": row.progress,
        "status_message": row.status_message,
        "error": row.error,
        "cleanup_reason": row.cleanup_reason,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
        "last_activity_at": iso(row.last_activity_at),
        "ready_at": iso(row.ready_at),
        "expires_at": iso(row.expires_at),
        "max_expires_at": iso(row.max_expires_at),
        "remaining_seconds": max(0, manager.remaining_seconds(row)),
        "stats": stats,
        "warnings": [str(item) for item in stats.get("warnings", [])][:20]
        if isinstance(stats.get("warnings"), list)
        else [],
    }


def live_session_metadata(row: RepoSession) -> dict | None:
    """Merge live index metadata (embedder/vector backend) when the index is present."""
    from app.services.sessions import registry

    index = registry.get(row.id)
    if index is None:
        return None
    return {
        "loaded": True,
        "embedding": {"backend": index.embedder_name, "dim": index.embedding_dim},
        "chunks": len(index.chunks),
        "vector_store": getattr(index.vector_store, "backend", None),
    }
