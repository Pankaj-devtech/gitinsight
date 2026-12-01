"""Regression tests for first-use database initialisation in production.

Production runs with ``AUTO_CREATE_TABLES=false``, so nothing initialises the engine before the
startup maintenance task and the health endpoints first touch the database. ``get_session_factory``
used to re-acquire its own non-reentrant lock through ``get_engine`` and deadlock forever.

These tests run in a fresh interpreter so that a regression cannot hang the pytest process; the
child uses ``faulthandler`` to dump the stack and exit instead of blocking indefinitely.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run(
    script: str, *, db_path: Path, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PYTHONPATH": str(BACKEND_DIR),
        "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        "AUTO_CREATE_TABLES": "false",
        "EMBEDDING_BACKEND": "hashing",
        "VECTOR_STORE": "numpy",
        "LLM_PROVIDER": "extractive",
        "RERANK_ENABLED": "false",
        "LOG_LEVEL": "WARNING",
        "LOG_JSON": "false",
        **(extra_env or {}),
    }
    try:
        return subprocess.run(
            [sys.executable, "-c", textwrap.dedent(script)],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=45,
        )
    except subprocess.TimeoutExpired as exc:  # pragma: no cover - only on regression
        raise AssertionError(
            f"first-use initialisation timed out; stdout={exc.stdout!r} stderr={exc.stderr!r}"
        ) from exc


def test_session_factory_first_use_does_not_deadlock(tmp_path):
    script = """
        import faulthandler

        faulthandler.dump_traceback_later(20, exit=True)

        from app.db.session import get_session_factory

        factory = get_session_factory()
        print("FACTORY_OK", factory is not None)
    """
    result = _run(script, db_path=tmp_path / "factory.db", extra_env={"ENVIRONMENT": "test"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert "FACTORY_OK True" in result.stdout


def test_production_health_endpoints_work_with_uninitialised_engine(tmp_path):
    script = """
        import faulthandler

        faulthandler.dump_traceback_later(30, exit=True)

        from fastapi.testclient import TestClient

        from app.main import create_app

        app = create_app()
        with TestClient(app) as client:
            onrender = client.get(
                "/api/v1/system/health",
                headers={"Host": "gitinsight-api.onrender.com"},
            )
            internal = client.get(
                "/api/v1/system/health",
                headers={"Host": "10.20.30.40:10000"},
            )
            legacy = client.get("/health", headers={"Host": "gitinsight-api.onrender.com"})

        assert onrender.status_code == 200, (onrender.status_code, onrender.text)
        assert internal.status_code == 200, (internal.status_code, internal.text)
        assert legacy.status_code == 200, (legacy.status_code, legacy.text)
        print(
            "HEALTH_OK",
            onrender.json()["status"],
            internal.json()["status"],
            legacy.json()["status"],
        )
    """
    result = _run(
        script,
        db_path=tmp_path / "health.db",
        extra_env={
            "ENVIRONMENT": "production",
            "JWT_SECRET_KEY": "test-secret-key-for-subprocess-only-0123456789",
            "ALLOWED_HOSTS": ".onrender.com,localhost,127.0.0.1",
            "DOCS_ENABLED": "false",
            "CLEANUP_ON_STARTUP": "false",
            "CLEANUP_ON_SHUTDOWN": "false",
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "HEALTH_OK ok ok ok" in result.stdout
