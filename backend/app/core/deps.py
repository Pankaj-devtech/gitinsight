"""Authentication and authorization dependencies."""

from __future__ import annotations

from datetime import datetime

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import AuthError, ConflictError, SessionExpiredError
from app.core.security import DUMMY_PASSWORD_HASH, decode_access_token, needs_rehash, verify_password
from app.db.base import utcnow
from app.db.models import RepoSession, SessionStatus, User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


def _load_user_from_token(token: str, db: Session) -> User:
    payload = decode_access_token(token)
    user_id = payload.get("sub")
    token_version = payload.get("ver")
    if not user_id or token_version is None:
        raise AuthError("Invalid authentication token.", code="invalid_token")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthError("Account not found or disabled.", code="account_unavailable")
    if int(token_version) != int(user.token_version):
        raise AuthError("This session has been signed out. Please sign in again.", code="token_revoked")
    return user


def get_current_user_from_request(request: Request, db: Session) -> User:
    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        raise AuthError("Authentication required.", code="missing_token")
    return _load_user_from_token(auth_header.split(" ", 1)[1].strip(), db)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthError("Authentication required.", code="missing_token")
    return _load_user_from_token(credentials.credentials, db)


def authenticate_user(db: Session, email: str, password: str) -> User:
    email = email.strip().lower()
    user = db.query(User).filter(User.email == email).one_or_none()
    # Always run a verification to reduce timing signal for unknown accounts.
    stored = user.password_hash if user else DUMMY_PASSWORD_HASH
    valid = verify_password(password, stored)
    if user is None or not valid:
        raise AuthError("Incorrect email or password.", code="invalid_credentials")
    if not user.is_active:
        raise AuthError("Account is disabled.", code="account_disabled")
    if needs_rehash(user.password_hash):
        from app.core.security import hash_password

        user.password_hash = hash_password(password)
    user.last_login_at = utcnow()
    db.commit()
    return user


def get_owned_session(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RepoSession:
    """Resolve a session by (id, owner) and enforce backend-side expiry.

    Returning 404 for another user's session prevents ID enumeration.
    """
    repo_session = (
        db.query(RepoSession)
        .filter(RepoSession.id == session_id, RepoSession.user_id == user.id)
        .one_or_none()
    )
    if repo_session is None:
        from app.core.errors import NotFoundError

        raise NotFoundError("Repository session not found.")

    now = utcnow()
    if repo_session.status == SessionStatus.EXPIRED:
        raise SessionExpiredError("This repository session has expired. Start a new analysis.")
    if repo_session.status == SessionStatus.FAILED:
        raise ConflictError(
            repo_session.error or "This repository session failed to index. Start a new one.",
            code="session_failed",
        )
    if now >= repo_session.expires_at or now >= repo_session.max_expires_at:
        from app.services.sessions.manager import expire_session

        expire_session(db, repo_session, reason="inactivity_timeout")
        raise SessionExpiredError(
            "This repository session expired after inactivity. Start a new analysis."
        )

    repo_session.last_activity_at = now
    new_expiry = now + _inactivity_delta()
    if new_expiry > repo_session.max_expires_at:
        new_expiry = repo_session.max_expires_at
    repo_session.expires_at = new_expiry
    db.commit()
    return repo_session


def _inactivity_delta():
    from datetime import timedelta

    from app.config import get_settings

    return timedelta(minutes=get_settings().session_inactivity_minutes)


def require_ready(repo_session: RepoSession) -> RepoSession:
    if repo_session.status != SessionStatus.READY:
        raise ConflictError(
            f"Repository is not ready yet (status: {repo_session.status}).",
            code="session_not_ready",
        )
    return repo_session
