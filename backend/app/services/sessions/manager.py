"""Temporary repository session lifecycle and cleanup.

Guarantees:
- workspace directories are UUID-named direct children of SESSIONS_ROOT
- source code is never written to the database
- expiry is enforced by the backend (not the UI)
- cleanup is idempotent and never deletes paths outside SESSIONS_ROOT
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import utcnow
from app.db.models import RepoSession, SessionStatus
from app.services.sessions import registry
from app.services.security.paths import (
    is_uuid_name,
    safe_delete_tree,
)

logger = logging.getLogger("gitinsight.sessions")


def sessions_root() -> Path:
    root = get_settings().resolved_sessions_root
    root.mkdir(parents=True, exist_ok=True)
    return root


def create_workspace(session_id: str) -> Path:
    if not is_uuid_name(session_id):
        raise ValueError("Invalid session id for workspace creation")
    root = sessions_root()
    session_dir = root / session_id
    session_dir.mkdir(parents=True, exist_ok=False)
    return session_dir / "repo"


def create_session(
    db: Session,
    *,
    user_id: str,
    repo_url: str,
    owner: str,
    name: str,
    branch: str | None,
) -> RepoSession:
    settings = get_settings()
    now = utcnow()
    session_id = _new_session_id()
    workspace = create_workspace(session_id)
    row = RepoSession(
        id=session_id,
        user_id=user_id,
        repo_url=repo_url,
        repo_owner=owner,
        repo_name=name,
        branch=branch,
        status=SessionStatus.PENDING,
        progress=0,
        status_message="Queued",
        created_at=now,
        updated_at=now,
        last_activity_at=now,
        expires_at=now + timedelta(minutes=settings.session_inactivity_minutes),
        max_expires_at=now + timedelta(minutes=settings.session_max_lifetime_minutes),
        workspace_dir=str(workspace),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    logger.info("session created id=%s repo=%s/%s", session_id, owner, name)
    return row


def _new_session_id() -> str:
    import uuid

    return str(uuid.uuid4())


def session_directory(session_id: str) -> Path:
    if not is_uuid_name(session_id):
        raise ValueError("Invalid session id")
    return sessions_root() / session_id


def purge_workspace(session_id: str) -> bool:
    """Delete the whole per-session directory and drop its in-memory index."""
    registry.remove(session_id)
    try:
        session_dir = session_directory(session_id)
    except ValueError:
        return False
    deleted = safe_delete_tree(session_dir, sessions_root(), require_direct_child=True)
    if deleted:
        logger.info("workspace purged for session %s", session_id)
    else:
        logger.warning("workspace cleanup failed for session %s", session_id)
    return deleted


def expire_session(
    db: Session,
    repo_session: RepoSession,
    *,
    reason: str,
    commit: bool = True,
) -> bool:
    """Purge artifacts and mark a session expired. Safe to call repeatedly."""
    from app.services.jobs.runner import job_runner

    job_runner.cancel(repo_session.id)
    cleaned = purge_workspace(repo_session.id)
    if repo_session.status != SessionStatus.EXPIRED:
        repo_session.status = SessionStatus.EXPIRED
        repo_session.cleanup_reason = reason
        repo_session.status_message = _expiry_message(reason)
        repo_session.error = None
        repo_session.progress = 100
        cleaned_at = utcnow()
        repo_session.cleaned_at = cleaned_at
        repo_session.updated_at = cleaned_at
    if cleaned:
        repo_session.workspace_dir = None
    if commit:
        db.commit()
    return cleaned


def _expiry_message(reason: str) -> str:
    return {
        "inactivity_timeout": "Session expired after inactivity.",
        "max_lifetime": "Session reached its maximum lifetime.",
        "user_terminated": "Session terminated by the user.",
        "backend_restart": "Session ended because the backend restarted.",
        "backend_shutdown": "Session ended because the backend shut down.",
        "index_missing": "Session index was lost and the session was cleaned up.",
        "manual_cleanup": "Session cleaned up.",
    }.get(reason, "Session expired.")


def terminate_session(db: Session, repo_session: RepoSession) -> bool:
    return expire_session(db, repo_session, reason="user_terminated")


def purge_expired_sessions(db: Session) -> dict[str, int]:
    now = utcnow()
    active = (
        db.query(RepoSession)
        .filter(RepoSession.status.in_(list(SessionStatus.IN_FLIGHT | {SessionStatus.READY})))
        .all()
    )
    counts = {"inactivity": 0, "max_lifetime": 0, "retried": 0, "orphans": 0}
    for repo_session in active:
        try:
            if now >= repo_session.max_expires_at:
                expire_session(db, repo_session, reason="max_lifetime")
                counts["max_lifetime"] += 1
            elif now >= repo_session.expires_at:
                expire_session(db, repo_session, reason="inactivity_timeout")
                counts["inactivity"] += 1
        except Exception as exc:  # cleanup failures must not stop the loop
            logger.warning("expiry failed for session %s: %s", repo_session.id, type(exc).__name__)
            db.rollback()

    # Retry workspaces left behind by failed cleanups.
    pending = db.query(RepoSession).filter(RepoSession.workspace_dir.isnot(None)).all()
    for repo_session in pending:
        if repo_session.status == SessionStatus.EXPIRED:
            if purge_workspace(repo_session.id):
                repo_session.workspace_dir = None
                repo_session.cleaned_at = utcnow()
                counts["retried"] += 1
            try:
                db.commit()
            except Exception:
                db.rollback()

    counts["orphans"] = scan_orphans(db)
    return counts


def scan_orphans(db: Session) -> int:
    root = sessions_root()
    allowed = {
        row.id
        for row in db.query(RepoSession.id, RepoSession.workspace_dir)
        .filter(RepoSession.workspace_dir.isnot(None))
        .all()
    }
    removed = 0
    try:
        children = list(root.iterdir())
    except OSError:
        return 0
    for child in children:
        if child.name in allowed:
            continue
        if not is_uuid_name(child.name):
            # Never touch anything that is not a GitInsight session directory.
            continue
        if safe_delete_tree(child, root, require_direct_child=True):
            removed += 1
            logger.info("orphan workspace removed: %s", child.name)
    return removed


def cleanup_all(db: Session, *, reason: str) -> int:
    """Invalidate every live session and purge its workspace (startup/shutdown)."""
    rows = (
        db.query(RepoSession)
        .filter(
            (RepoSession.workspace_dir.isnot(None))
            | (RepoSession.status.in_(list(SessionStatus.IN_FLIGHT | {SessionStatus.READY})))
        )
        .all()
    )
    count = 0
    for repo_session in rows:
        try:
            expire_session(db, repo_session, reason=reason)
            count += 1
        except Exception as exc:
            logger.warning("cleanup failed for %s: %s", repo_session.id, type(exc).__name__)
            db.rollback()
    registry.clear()
    scan_orphans(db)
    logger.info("cleanup completed (%s): %s sessions", reason, count)
    return count


def remaining_seconds(repo_session: RepoSession) -> int:
    now = utcnow()
    inactivity = max(0, int((repo_session.expires_at - now).total_seconds()))
    lifetime = max(0, int((repo_session.max_expires_at - now).total_seconds()))
    return min(inactivity, lifetime)
