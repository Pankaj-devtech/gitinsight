"""Host validation and system health behaviour."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app


def test_system_health_allows_internal_host_header(client):
    # Render's health checker may hit the container with an internal Host header.
    response = client.get("/api/v1/system/health", headers={"Host": "10.20.30.40:10000"})
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_legacy_health_allows_internal_host_header(client):
    response = client.get("/health", headers={"Host": "10.20.30.40:10000"})
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_api_routes_still_reject_untrusted_host(monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", ".onrender.com,localhost,127.0.0.1")
    get_settings.cache_clear()
    try:
        app = create_app()
        with TestClient(app, base_url="http://testserver") as local_client:
            ok = local_client.get("/api/v1/system/health", headers={"Host": "evil.example"})
            assert ok.status_code == 200

            blocked = local_client.get(
                "/api/v1/system/capabilities", headers={"Host": "evil.example"}
            )
            assert blocked.status_code == 400
            assert "Invalid host header" in blocked.text
    finally:
        get_settings.cache_clear()


def test_allowed_hosts_normalizes_leading_dot(monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", ".onrender.com,localhost")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert "*.onrender.com" in settings.allowed_host_list
    finally:
        get_settings.cache_clear()
