"""Startup lifecycle tests.

FastAPI must finish startup and let uvicorn bind to Render's $PORT even when restart cleanup is slow
or the database is unavailable. Cleanup is still performed, just off the blocking startup path.
"""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.main import create_app
from app.services.sessions import manager


@pytest.mark.asyncio
async def test_lifespan_does_not_block_on_slow_startup_cleanup(monkeypatch):
    started = threading.Event()
    release = threading.Event()

    def slow_cleanup(_db, *, reason: str) -> int:
        assert reason in {"backend_restart", "backend_shutdown"}
        started.set()
        release.wait(timeout=5)
        return 1

    monkeypatch.setattr(manager, "cleanup_all", slow_cleanup)
    app = create_app()

    # Entering the lifespan must complete quickly even though cleanup is still running.
    async with asyncio.timeout(3):
        async with app.router.lifespan_context(app):
            # Waiting must be non-blocking so the background task can actually run.
            started_ok = await asyncio.to_thread(started.wait, 3)
            assert started_ok, "startup cleanup never started"
            release.set()


@pytest.mark.asyncio
async def test_startup_cleanup_failure_does_not_stop_startup(monkeypatch):
    def failing_cleanup(_db, *, reason: str) -> int:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(manager, "cleanup_all", failing_cleanup)
    app = create_app()

    async with asyncio.timeout(3):
        async with app.router.lifespan_context(app):
            pass


@pytest.mark.asyncio
async def test_schema_initialization_is_still_performed_when_enabled(monkeypatch):
    app = create_app()
    called: list[bool] = []

    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: SimpleNamespace(
            auto_create_tables=True,
            cleanup_on_startup=False,
            cleanup_on_shutdown=False,
            cleanup_interval_seconds=60,
        ),
    )
    monkeypatch.setattr("app.main.init_db", lambda: called.append(True))

    async with asyncio.timeout(3):
        async with app.router.lifespan_context(app):
            assert called == [True]
