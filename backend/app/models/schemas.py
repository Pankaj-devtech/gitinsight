"""Pydantic request/response schemas for the public API."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


# --- Auth -----------------------------------------------------------------


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=8, max_length=256)

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        email = value.strip().lower()
        if not _EMAIL_RE.match(email):
            raise ValueError("Enter a valid email address.")
        return email


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        return value.strip().lower()


class UserOut(BaseModel):
    id: str
    email: str
    created_at: str | None = None
    last_login_at: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class MessageResponse(BaseModel):
    message: str


# --- Sessions -------------------------------------------------------------


class CreateSessionRequest(BaseModel):
    repo_url: str = Field(min_length=10, max_length=300)
    branch: str | None = Field(default=None, max_length=255)


class RepositoryOut(BaseModel):
    owner: str
    name: str
    slug: str
    url: str
    branch: str | None = None
    commit_sha: str | None = None


class SessionOut(BaseModel):
    id: str
    repository: RepositoryOut
    status: str
    progress: int
    status_message: str | None = None
    error: str | None = None
    cleanup_reason: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    last_activity_at: str | None = None
    ready_at: str | None = None
    expires_at: str | None = None
    max_expires_at: str | None = None
    remaining_seconds: int = 0
    stats: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class SessionListResponse(BaseModel):
    sessions: list[SessionOut]
    active_count: int


# --- Chat -----------------------------------------------------------------


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class CitationOut(BaseModel):
    marker: str
    file_path: str
    symbol: str
    symbol_type: str
    qualname: str
    start_line: int
    end_line: int
    score: float
    preview: str
    cited_in_answer: bool = False


class ChatResponse(BaseModel):
    answer: str
    citations: list[CitationOut]
    provider: str
    model: str
    grounded: bool
    retrieval_mode: str
    retrieval: dict
    warnings: list[str] = Field(default_factory=list)
    latency_ms: int = 0


# --- Files / symbols ------------------------------------------------------


class FileEntryOut(BaseModel):
    path: str
    language: str
    line_count: int
    symbol_count: int
    size_bytes: int
    is_test: bool = False


class FileListResponse(BaseModel):
    total: int
    files: list[FileEntryOut]
    languages: dict[str, int] = Field(default_factory=dict)


class FileContentResponse(BaseModel):
    path: str
    language: str
    content: str
    line_count: int
    truncated: bool = False


class SymbolOut(BaseModel):
    name: str
    qualname: str
    symbol_type: str
    file_path: str
    language: str
    start_line: int
    end_line: int
    signature: str
    docstring: str
    is_async: bool = False
    branch_count: int = 0


class SymbolSearchResponse(BaseModel):
    query: str
    total: int
    symbols: list[SymbolOut]


# --- Analysis requests ----------------------------------------------------


class ImpactRequest(BaseModel):
    commit_sha: str = Field(min_length=7, max_length=40)


class HealthRequest(BaseModel):
    refresh: bool = False


class PullRequestCommentRequest(BaseModel):
    comment: str = Field(min_length=10, max_length=60_000)
    confirm: bool = False


class CommitOut(BaseModel):
    sha: str
    short_sha: str
    summary: str
    author: str
    authored_at: str
    parents: list[str] = Field(default_factory=list)
