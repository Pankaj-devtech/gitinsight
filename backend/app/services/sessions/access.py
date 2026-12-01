"""Resolve the live in-memory index for a ready session."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.errors import SessionExpiredError
from app.db.models import RepoSession
from app.services.sessions import manager, registry
from app.services.sessions.registry import SessionIndex


def load_index(db: Session, repo_session: RepoSession) -> SessionIndex:
    """Return the session index or invalidate the session if it was lost.

    The index only lives in the backend process; after a restart (or a cleanup race) the
    database row can still say READY while the index is gone. Rather than fail opaquely we
    expire the session so the UI can start a new analysis.
    """
    index = registry.get(repo_session.id)
    if index is None:
        manager.expire_session(db, repo_session, reason="index_missing")
        raise SessionExpiredError(
            "The in-memory index for this session is no longer available "
            "(the backend may have restarted). Start a new analysis."
        )
    return index
