"""Account registration, login, identity and logout."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.deps import authenticate_user, get_current_user
from app.core.errors import ConflictError
from app.core.rate_limit import ip_rate_limit
from app.core.security import (
    create_access_token,
    hash_password,
    validate_password_strength,
)
from app.db.base import iso
from app.db.models import User
from app.db.session import get_db
from app.models.schemas import (
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    TokenResponse,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])

_auth_limit = ip_rate_limit("rate_limit_auth_per_minute")


def _user_payload(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        created_at=iso(user.created_at),
        last_login_at=iso(user.last_login_at),
    )


def _token_response(user: User) -> TokenResponse:
    token, expires_in = create_access_token(user.id, user.email, user.token_version)
    return TokenResponse(
        access_token=token, expires_in=expires_in, user=_user_payload(user)
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=201,
    dependencies=[Depends(_auth_limit)],
)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> TokenResponse:
    settings = get_settings()
    validate_password_strength(payload.password, settings.password_min_length)
    existing = db.query(User.id).filter(User.email == payload.email).one_or_none()
    if existing is not None:
        raise ConflictError(
            "An account with this email already exists. Try signing in instead.",
            code="email_taken",
        )
    user = User(email=payload.email, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "An account with this email already exists.", code="email_taken"
        ) from exc
    db.refresh(user)
    return _token_response(user)


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(_auth_limit)])
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = authenticate_user(db, payload.email, payload.password)
    return _token_response(user)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return _user_payload(user)


@router.post("/logout", response_model=MessageResponse)
def logout(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> MessageResponse:
    # Bump the token version so every previously issued token is rejected.
    user.token_version = int(user.token_version) + 1
    db.commit()
    return MessageResponse(message="Signed out. All tokens for this account are now invalid.")
