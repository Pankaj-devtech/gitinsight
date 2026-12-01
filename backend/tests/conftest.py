"""Shared pytest fixtures.

Environment is configured before application modules are imported so the settings cache and
database engine always point at an isolated temporary location.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from git import Actor, Repo

# Must be set before `app.*` imports happen anywhere.
os.environ["ENVIRONMENT"] = "test"
os.environ["EMBEDDING_BACKEND"] = "hashing"
os.environ["VECTOR_STORE"] = "numpy"
os.environ["LLM_PROVIDER"] = "extractive"
os.environ["RERANK_ENABLED"] = "false"
os.environ["GROQ_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["LOG_JSON"] = "false"

from app.config import reset_settings_cache  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.db.session import init_db, reset_engine  # noqa: E402
from app.services.jobs.runner import job_runner  # noqa: E402
from app.services.sessions import registry  # noqa: E402

SAMPLE_AUTH_V1 = '''"""Authentication helpers used by the sample project."""
from __future__ import annotations

import hashlib


def hash_password(password: str) -> str:
    """Return a deterministic hash for the given password."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


class AuthService:
    """Small authentication service."""

    def __init__(self, secret: str) -> None:
        self.secret = secret

    def verify(self, password: str, digest: str) -> bool:
        return hash_password(password) == digest
'''

SAMPLE_AUTH_V2 = SAMPLE_AUTH_V1 + '''

def issue_token(user_id: str) -> str:
    """Issue a fake token for the given user."""
    return hashlib.sha256(user_id.encode("utf-8")).hexdigest()
'''


@pytest.fixture(autouse=True)
def app_env(tmp_path, monkeypatch):
    """Isolated database, sessions root and settings for every test."""
    db_path = tmp_path / "gitinsight-test.db"
    sessions_root = tmp_path / "sessions"
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("SESSIONS_ROOT", str(sessions_root))
    monkeypatch.setenv("AUTO_CREATE_TABLES", "true")
    monkeypatch.setenv("EMBEDDING_BACKEND", "hashing")
    monkeypatch.setenv("VECTOR_STORE", "numpy")
    monkeypatch.setenv("LLM_PROVIDER", "extractive")
    monkeypatch.setenv("RERANK_ENABLED", "false")
    monkeypatch.setenv("DOCS_ENABLED", "true")
    monkeypatch.setenv("CLEANUP_ON_STARTUP", "true")
    monkeypatch.setenv("CLEANUP_ON_SHUTDOWN", "true")
    monkeypatch.setenv("MAX_ACTIVE_SESSIONS_PER_USER", "2")
    reset_settings_cache()
    reset_engine()
    init_db()
    limiter.reset()
    yield SimpleNamespace(db_path=db_path, sessions_root=sessions_root)
    registry.clear()
    job_runner.shutdown(wait=True)
    reset_engine()
    reset_settings_cache()


@pytest.fixture()
def client(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture()
def auth_headers(client) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "user@example.com", "password": "StrongPass123!"},
    )
    assert response.status_code == 201, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def sample_repo(tmp_path_factory) -> SimpleNamespace:
    """A small two-commit git repository used for cloning/impact tests."""
    root = tmp_path_factory.mktemp("sample_repo")
    (root / "pkg").mkdir()
    (root / "tests").mkdir()
    (root / "pkg" / "__init__.py").write_text('"""Sample package."""\n', encoding="utf-8")
    (root / "pkg" / "auth.py").write_text(SAMPLE_AUTH_V1, encoding="utf-8")
    (root / "pkg" / "models.py").write_text(
        '"""Data models."""\nfrom dataclasses import dataclass\n\n\n'
        "@dataclass\nclass User:\n    id: str\n    email: str\n",
        encoding="utf-8",
    )
    (root / "pkg" / "main.py").write_text(
        '"""Entry point."""\nfrom pkg.auth import hash_password\n\n\n'
        "def main() -> None:\n    print(hash_password('secret'))\n\n\n"
        'if __name__ == "__main__":\n    main()\n',
        encoding="utf-8",
    )
    (root / "tests" / "test_auth.py").write_text(
        "from pkg.auth import hash_password\n\n\n"
        "def test_hash_password_stable():\n"
        "    assert hash_password('a') == hash_password('a')\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text("# Sample\n\nA sample project.\n", encoding="utf-8")
    (root / ".env").write_text("SECRET_KEY=super-secret-value\n", encoding="utf-8")
    (root / "binary.bin").write_bytes(b"\x00\x01\x02\x03\xff\xfe")

    repo = Repo.init(root, initial_branch="main")
    actor = Actor("GitInsight Tests", "tests@example.com")
    repo.git.add("-A")
    first = repo.index.commit("Initial commit", author=actor, committer=actor)

    (root / "pkg" / "auth.py").write_text(SAMPLE_AUTH_V2, encoding="utf-8")
    repo.git.add("-A")
    second = repo.index.commit("Add token helper", author=actor, committer=actor)
    return SimpleNamespace(root=root, commits=[first.hexsha, second.hexsha])


@pytest.fixture()
def clone_override(monkeypatch, sample_repo):
    """Replace the network clone with a copy of the local sample repository."""
    from app.services.git_ops.repository import CloneResult
    from app.services.indexing import pipeline

    def fake_clone(ref, destination, *, branch=None, preflight=True):  # noqa: ANN001
        destination = Path(destination)
        if destination.exists():
            shutil.rmtree(destination, ignore_errors=True)
        destination.parent.mkdir(parents=True, exist_ok=True)
        repo = Repo.clone_from(
            str(sample_repo.root),
            str(destination),
            multi_options=["--no-hardlinks"],
            branch="main",
        )
        return CloneResult(
            repo_root=destination,
            commit_sha=repo.head.commit.hexsha,
            default_branch="main",
            size_bytes=sum(
                path.stat().st_size for path in destination.rglob("*") if path.is_file()
            ),
            file_count=sum(1 for path in destination.rglob("*") if path.is_file()),
            metadata=None,
        )

    monkeypatch.setattr(pipeline, "clone_repository", fake_clone)
    return fake_clone


@pytest.fixture()
def indexed_session(app_env, clone_override, sample_repo):
    """Run the indexing pipeline synchronously and expose the live index."""
    from app.db.models import User
    from app.db.session import get_session_factory
    from app.services.indexing.pipeline import index_session
    from app.services.sessions import manager

    db = get_session_factory()()
    user = User(email="pipeline@example.com", password_hash="not-used")
    db.add(user)
    db.commit()
    db.refresh(user)
    row = manager.create_session(
        db,
        user_id=user.id,
        repo_url="https://github.com/example/sample",
        owner="example",
        name="sample",
        branch="main",
    )
    index_session(row.id)
    db.expire_all()
    row = db.get(type(row), row.id)
    assert row is not None
    assert row.status == "ready", row.error
    index = registry.require(row.id)
    try:
        yield SimpleNamespace(db=db, row=row, index=index, user=user, repo=sample_repo)
    finally:
        db.close()
