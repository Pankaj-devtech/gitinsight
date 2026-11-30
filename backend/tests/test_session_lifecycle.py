"""Session lifecycle: temporary workspaces, expiry and cleanup guarantees."""

from __future__ import annotations

from datetime import timedelta

from app.config import get_settings
from app.db.base import utcnow
from app.db.models import RepoSession, SessionStatus, User
from app.db.session import get_session_factory
from app.services.sessions import manager, registry


def _make_user(db, email: str = "lifecycle@example.com") -> User:  # noqa: ANN001
    user = User(email=email, password_hash="not-used")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _make_session(db, user) -> RepoSession:  # noqa: ANN001
    return manager.create_session(
        db,
        user_id=user.id,
        repo_url="https://github.com/example/sample",
        owner="example",
        name="sample",
        branch="main",
    )


def test_create_session_makes_temp_workspace_and_metadata(app_env) -> None:
    db = get_session_factory()()
    try:
        user = _make_user(db)
        row = _make_session(db, user)
        assert row.status == SessionStatus.PENDING
        assert row.workspace_dir
        workspace = manager.session_directory(row.id)
        assert workspace.exists()
        assert workspace.parent == app_env.sessions_root.resolve()
        assert row.expires_at > row.created_at
        assert row.max_expires_at > row.expires_at
        # Only metadata is stored: no source code columns/fields on the row.
        assert all(
            not key.startswith("source") for key in RepoSession.__mapper__.columns.keys()
        )
        assert manager.remaining_seconds(row) > 0
    finally:
        db.close()


def test_terminate_purges_workspace_and_is_idempotent(app_env) -> None:
    db = get_session_factory()()
    try:
        user = _make_user(db)
        row = _make_session(db, user)
        workspace = manager.session_directory(row.id)
        (workspace / "pkg").mkdir(parents=True)
        (workspace / "pkg" / "a.py").write_text("x = 1\n", encoding="utf-8")

        assert manager.terminate_session(db, row) is True
        db.refresh(row)
        assert row.status == SessionStatus.EXPIRED
        assert row.cleanup_reason == "user_terminated"
        assert row.cleaned_at is not None
        assert not workspace.exists()
        assert row.workspace_dir is None

        # Repeated termination must not raise or change the outcome.
        assert manager.terminate_session(db, row) is not None
        db.refresh(row)
        assert row.status == SessionStatus.EXPIRED
    finally:
        db.close()


def test_purge_expired_sessions_handles_inactivity_and_max_lifetime(app_env) -> None:
    db = get_session_factory()()
    try:
        user = _make_user(db)
        inactive = _make_session(db, user)
        lifetimes = _make_session(db, user)
        healthy = _make_session(db, user)

        now = utcnow()
        inactive.expires_at = now - timedelta(seconds=5)
        inactive.max_expires_at = now + timedelta(minutes=30)
        lifetimes.expires_at = now + timedelta(minutes=30)
        lifetimes.max_expires_at = now - timedelta(seconds=5)
        db.commit()

        counts = manager.purge_expired_sessions(db)
        assert counts["inactivity"] == 1
        assert counts["max_lifetime"] == 1

        db.refresh(inactive)
        db.refresh(lifetimes)
        db.refresh(healthy)
        assert inactive.status == SessionStatus.EXPIRED
        assert inactive.cleanup_reason == "inactivity_timeout"
        assert lifetimes.status == SessionStatus.EXPIRED
        assert lifetimes.cleanup_reason == "max_lifetime"
        assert healthy.status == SessionStatus.PENDING
        assert manager.session_directory(healthy.id).exists()
        assert not manager.session_directory(inactive.id).exists()
    finally:
        db.close()


def test_scan_orphans_only_removes_uuid_directories(app_env) -> None:
    db = get_session_factory()()
    try:
        user = _make_user(db)
        row = _make_session(db, user)

        stray = app_env.sessions_root / "11111111-2222-3333-4444-555555555555"
        (stray / "repo").mkdir(parents=True)
        (stray / "repo" / "secret.txt").write_text("x", encoding="utf-8")
        keep = app_env.sessions_root / "not-a-session"
        keep.mkdir()
        (keep / "user-file.txt").write_text("keep me", encoding="utf-8")

        removed = manager.scan_orphans(db)
        assert removed == 1
        assert not stray.exists()
        assert keep.exists()
        assert manager.session_directory(row.id).exists()
    finally:
        db.close()


def test_cleanup_all_invalidates_everything(app_env) -> None:
    db = get_session_factory()()
    try:
        user = _make_user(db)
        first = _make_session(db, user)
        second = _make_session(db, user)
        registry.register(_fake_index(first.id))

        cleaned = manager.cleanup_all(db, reason="backend_restart")
        assert cleaned == 2
        assert registry.count() == 0

        db.refresh(first)
        db.refresh(second)
        for row in (first, second):
            assert row.status == SessionStatus.EXPIRED
            assert row.cleanup_reason == "backend_restart"
            assert not manager.session_directory(row.id).exists()
    finally:
        db.close()


def _fake_index(session_id: str):  # noqa: ANN001
    from app.services.sessions.registry import SessionIndex

    return SessionIndex(
        session_id=session_id,
        repo_slug="example/sample",
        repo_owner="example",
        repo_name="sample",
        repo_url="https://github.com/example/sample",
        repo_root=get_settings().resolved_sessions_root,
        parsed=None,
        chunks=[],
        vectors=_EmptyVectors(),
        vector_store=None,
        bm25=None,
        graph=None,
        graph_summary={},
        file_map={},
        stats={},
        embedder=None,
        embedder_name="hashing",
        embedding_dim=384,
    )


class _EmptyVectors:
    nbytes = 0
