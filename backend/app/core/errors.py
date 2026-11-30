"""Typed application errors that map to safe HTTP responses."""

from __future__ import annotations


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"


class AuthError(AppError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class RateLimitError(AppError):
    status_code = 429
    code = "rate_limited"


class PayloadTooLargeError(AppError):
    status_code = 413
    code = "payload_too_large"


class UpstreamError(AppError):
    status_code = 502
    code = "upstream_error"


class SessionExpiredError(AppError):
    status_code = 410
    code = "session_expired"


class RepositoryError(AppError):
    status_code = 400
    code = "repository_error"


def safe_message(exc: BaseException, fallback: str = "Something went wrong.") -> str:
    if isinstance(exc, AppError):
        return exc.message
    return fallback
