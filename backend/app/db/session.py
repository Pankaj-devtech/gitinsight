"""Database engine and session management (SQLAlchemy 2.x)."""

from __future__ import annotations

import logging
from collections.abc import Generator
from pathlib import Path
from threading import RLock

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

logger = logging.getLogger("gitinsight.db")

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
# Reentrant so nested initialisation paths cannot deadlock. `get_session_factory` also resolves
# the engine before taking this lock; see the comment there.
_lock = RLock()


def _make_engine(url: str) -> Engine:
    kwargs: dict = {"pool_pre_ping": True, "future": True}
    if url.startswith("sqlite"):
        if ":memory:" not in url:
            # Ensure the parent directory exists for file-backed SQLite.
            path = url.split("sqlite:///", 1)[-1]
            if path:
                Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        settings = get_settings()
        kwargs["pool_size"] = settings.db_pool_size
        kwargs["max_overflow"] = settings.db_pool_size
        kwargs["pool_recycle"] = settings.db_pool_recycle_seconds
    return create_engine(url, **kwargs)


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        with _lock:
            if _engine is None:
                settings = get_settings()
                url = settings.database_url
                _engine = _make_engine(url)
                if url.startswith("sqlite"):
                    @event.listens_for(_engine, "connect")
                    def _set_sqlite_pragma(dbapi_connection, _record):  # noqa: ANN001
                        cursor = dbapi_connection.cursor()
                        cursor.execute("PRAGMA foreign_keys=ON")
                        cursor.execute("PRAGMA journal_mode=WAL")
                        cursor.close()
                logger.info("database engine created (%s)", url.split("@")[-1])
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is not None:
        return _session_factory
    # Resolve the engine first, outside the factory lock. `get_engine` acquires `_lock` itself,
    # so calling it while holding `_lock` would nest the acquisition. That deadlocked on the
    # very first database access in production, where AUTO_CREATE_TABLES=false means nothing
    # has initialised the engine yet. Keeping the two initialisation steps independent makes
    # concurrent first use safe without relying on lock re-entrancy.
    engine = get_engine()
    with _lock:
        if _session_factory is None:
            _session_factory = sessionmaker(
                bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
            )
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


def reset_engine() -> None:
    """Test helper: dispose the engine so a new DATABASE_URL is used."""
    global _engine, _session_factory
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None


def init_db() -> None:
    from app.db import models  # noqa: F401  (register mappers)
    from app.db.base import Base

    engine = get_engine()
    Base.metadata.create_all(bind=engine)
