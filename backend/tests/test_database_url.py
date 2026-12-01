"""Database URL normalization tests.

The deployed driver is psycopg2. Hosts such as Neon hand out plain ``postgresql://`` URLs, which
SQLAlchemy would otherwise resolve to a different driver. These tests pin the normalisation used by
both the application engine and Alembic.
"""

from __future__ import annotations

import pytest

from app.config import Settings


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "postgresql://user:pass@host.example/db?sslmode=require",
            "postgresql+psycopg2://user:pass@host.example/db?sslmode=require",
        ),
        (
            "postgres://user:pass@host.example/db",
            "postgresql+psycopg2://user:pass@host.example/db",
        ),
        (
            "postgresql+psycopg://user:pass@host.example/db",
            "postgresql+psycopg2://user:pass@host.example/db",
        ),
        (
            "postgresql+psycopg2://user:pass@host.example/db",
            "postgresql+psycopg2://user:pass@host.example/db",
        ),
        ("sqlite:///./data/gitinsight.db", "sqlite:///./data/gitinsight.db"),
    ],
)
def test_database_url_uses_installed_driver(raw: str, expected: str):
    assert Settings(database_url=raw).database_url == expected
