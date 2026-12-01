"""Temporary repository session lifecycle endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.deps import get_current_user, get_owned_session
from app.core.errors import ConflictError, NotFoundError
from app.core.rate_limit import user_rate_limit
from app.db.models import RepoSession, SessionStatus, User
from app.db.session import get_db
from app.models.schemas import (
    CreateSessionRequest,
    SessionListResponse,
    SessionOut,
)
from app.services.indexing.pipeline import index_session
from app.services.jobs.runner import job_runner
from app.services.security.urls import validate_branch, validate_repo_url
from app.services.sessions import manager
from app.services.sessions.serializers import live_session_metadata, session_payload

router = APIRouter(prefix="/sessions", tags=["sessions"])

_create_limit = user_rate_limit("rate_limit_session_create_per_minute")
_ACTIVE_STATUSES = list(SessionStatus.IN_FLIGHT | {SessionStatus.READY})


@router.post("", response_model=SessionOut, status_code=202)
def create_session(
    payload: CreateSessionRequest,
    user: User = Depends(_create_limit),
    db: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    ref = validate_repo_url(payload.repo_url)
    branch = validate_branch(payload.branch)

    active = (
        db.query(RepoSession)
        .filter(
            RepoSession.user_id == user.id,
            RepoSession.status.in_(_ACTIVE_STATUSES),
        )
        .count()
    )
    if active >= settings.max_active_sessions_per_user:
        raise ConflictError(
            f"You already have {active} active repository session(s). "
            f"The limit is {settings.max_active_sessions_per_user}. "
            "End an existing analysis before starting another.",
            code="too_many_active_sessions",
        )

    row = manager.create_session(
        db,
        user_id=user.id,
        repo_url=ref.canonical_url,
        owner=ref.owner,
        name=ref.name,
        branch=branch,
    )
    if not job_runner.submit(row.id, index_session, row.id):
        manager.expire_session(db, row, reason="manual_cleanup")
        raise ConflictError(
            "The indexing queue is busy. Please try again in a moment.",
            code="queue_busy",
        )
    return session_payload(row)


@router.get("", response_model=SessionListResponse)
def list_sessions(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    limit: int = Query(default=25, ge=1, le=100),
) -> dict:
    rows = (
        db.query(RepoSession)
        .filter(RepoSession.user_id == user.id)
        .order_by(RepoSession.created_at.desc())
        .limit(limit)
        .all()
    )
    active = (
        db.query(RepoSession)
        .filter(
            RepoSession.user_id == user.id,
            RepoSession.status.in_(_ACTIVE_STATUSES),
        )
        .count()
    )
    return {
        "sessions": [
            session_payload(row, live=live_session_metadata(row)) for row in rows
        ],
        "active_count": active,
    }


@router.get("/{session_id}", response_model=SessionOut)
def get_session(
    repo_session: RepoSession = Depends(get_owned_session),
) -> dict:
    return session_payload(repo_session, live=live_session_metadata(repo_session))


@router.delete("/{session_id}", response_model=SessionOut)
def terminate_session(
    session_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    row = (
        db.query(RepoSession)
        .filter(RepoSession.id == session_id, RepoSession.user_id == user.id)
        .one_or_none()
    )
    if row is None:
        raise NotFoundError("Repository session not found.")
    if row.status != SessionStatus.EXPIRED:
        manager.terminate_session(db, row)
        db.refresh(row)
    return session_payload(row)
