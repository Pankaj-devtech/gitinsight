"""Operational endpoints: health, capabilities and metrics."""

from __future__ import annotations

import importlib.util
import time

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.deps import get_current_user
from app.db.base import utcnow
from app.db.models import RepoSession, SessionStatus, User
from app.db.session import get_db
from app.services.jobs.runner import job_runner
from app.services.sessions import registry

router = APIRouter(prefix="/system", tags=["system"])

_STARTED_AT = time.time()
_ACTIVE_STATUSES = list(SessionStatus.IN_FLIGHT | {SessionStatus.READY})


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


@router.get("/health")
def system_health(db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    database_ok = True
    database_error = None
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - health endpoint must not raise
        database_ok = False
        database_error = type(exc).__name__
    return {
        "status": "ok" if database_ok else "degraded",
        "service": settings.app_name,
        "environment": settings.environment,
        "time": utcnow().isoformat() + "Z",
        "uptime_seconds": int(time.time() - _STARTED_AT),
        "checks": {
            "database": {"ok": database_ok, "error": database_error},
            "in_memory_indexes": registry.count(),
            "jobs_running": job_runner.running_count(),
            "cleanup_enabled": True,
        },
        "llm_provider": settings.resolved_llm_provider(),
        "embeddings": settings.embedding_backend,
        "vector_store": settings.vector_store,
    }


@router.get("/capabilities")
def capabilities() -> dict:
    settings = get_settings()
    sentence_transformers = _module_available("sentence_transformers")
    chroma = _module_available("chromadb")
    return {
        "version": "2.0.0",
        "llm": {
            "active": settings.resolved_llm_provider(),
            "providers": [
                {
                    "name": "groq",
                    "configured": bool(settings.groq_api_key),
                    "model": settings.groq_model,
                    "free_tier": True,
                },
                {
                    "name": "gemini",
                    "configured": bool(settings.gemini_api_key),
                    "model": settings.gemini_model,
                    "free_tier": True,
                },
                {
                    "name": "extractive",
                    "configured": True,
                    "model": "none",
                    "free_tier": True,
                    "note": "Deterministic offline fallback; not an LLM.",
                },
            ],
            "ai_enabled": settings.resolved_llm_provider() in {"groq", "gemini"},
        },
        "retrieval": {
            "hybrid": ["dense", "bm25", "reciprocal_rank_fusion"],
            "rerank_enabled": settings.rerank_enabled,
            "rerank_available": sentence_transformers,
            "embedding_backend": settings.embedding_backend,
            "sentence_transformers_available": sentence_transformers,
            "vector_store": settings.vector_store,
            "chromadb_available": chroma,
        },
        "github": {
            "token_configured": bool(settings.github_token),
            "pr_comment_posting": bool(settings.github_token)
            and settings.allow_pr_comment_posting,
        },
        "limits": {
            "max_repo_size_mb": settings.max_repo_size_mb,
            "max_indexable_files": settings.max_indexable_files,
            "max_file_size_kb": settings.max_file_size_kb,
            "max_index_bytes": settings.max_total_index_bytes,
            "max_active_sessions_per_user": settings.max_active_sessions_per_user,
            "session_inactivity_minutes": settings.session_inactivity_minutes,
            "session_max_lifetime_minutes": settings.session_max_lifetime_minutes,
        },
        "privacy": {
            "code_persisted": False,
            "embeddings_persisted": False,
            "indexes_persisted": False,
            "temporary_workspaces": True,
            "note": (
                "Repository code, chunks, embeddings and indexes live only in memory or in "
                "temporary workspace directories that are deleted on expiry, restart and shutdown."
            ),
        },
        "features": [
            "grounded_chat",
            "hybrid_retrieval",
            "ast_parsing",
            "code_graph",
            "commit_impact",
            "code_health",
            "pr_review",
        ],
    }


@router.get("/metrics")
def metrics(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    settings = get_settings()
    total = db.query(RepoSession).filter(RepoSession.user_id == user.id).count()
    active = (
        db.query(RepoSession)
        .filter(
            RepoSession.user_id == user.id, RepoSession.status.in_(_ACTIVE_STATUSES)
        )
        .count()
    )
    ready = (
        db.query(RepoSession)
        .filter(
            RepoSession.user_id == user.id, RepoSession.status == SessionStatus.READY
        )
        .count()
    )
    return {
        "time": utcnow().isoformat() + "Z",
        "uptime_seconds": int(time.time() - _STARTED_AT),
        "process": {
            "in_memory_indexes": registry.count(),
            "approximate_index_bytes": registry.approximate_memory_bytes(),
            "jobs_running": job_runner.running_count(),
        },
        "user_sessions": {"total": total, "active": active, "ready": ready},
        "limits": {
            "max_active_sessions_per_user": settings.max_active_sessions_per_user,
            "job_workers": settings.job_workers,
        },
        "note": (
            "Rate limits and indexes are per backend process. Metrics are local to this instance."
        ),
    }
