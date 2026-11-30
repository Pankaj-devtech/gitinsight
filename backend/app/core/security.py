"""Password hashing (Argon2id) and JWT access tokens."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.config import get_settings
from app.core.errors import AuthError, ValidationError

logger = logging.getLogger("gitinsight.security")

# Argon2id defaults from argon2-cffi; tuned for interactive logins.
_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)

# Real hash of an unguessable throwaway value, used to equalise timing for unknown accounts.
DUMMY_PASSWORD_HASH = _hasher.hash("gitinsight-dummy-password-not-used")

def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, ValueError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except (InvalidHashError, ValueError):
        return False


def create_access_token(user_id: str, email: str, token_version: int) -> tuple[str, int]:
    settings = get_settings()
    expires_in = settings.access_token_expire_minutes * 60
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "ver": token_version,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_in)).timestamp()),
        "jti": uuid.uuid4().hex,
        "iss": "gitinsight",
    }
    token = jwt.encode(payload, settings.effective_jwt_secret, algorithm=settings.jwt_algorithm)
    return token, expires_in


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.effective_jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub", "iat", "ver"]},
            issuer="gitinsight",
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("Your session has expired. Please sign in again.", code="token_expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError("Invalid authentication token.", code="invalid_token") from exc
    return payload


def validate_password_strength(password: str, min_length: int) -> None:
    if len(password) < min_length:
        raise ValidationError(
            f"Password must be at least {min_length} characters long.", code="weak_password"
        )
    if len(password) > 256:
        raise ValidationError("Password is too long (max 256 characters).", code="weak_password")
    if password.strip() != password:
        raise ValidationError(
            "Password must not start or end with whitespace.", code="weak_password"
        )
    if password.isdigit() or password.isalpha():
        raise ValidationError(
            "Password must contain more than one character class (letters and digits/symbols).",
            code="weak_password",
        )
