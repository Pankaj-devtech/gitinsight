"""Authentication API: registration, login, revocation and validation."""

from __future__ import annotations

VALID = {"email": "User@Example.com", "password": "StrongPass123!"}


def test_register_normalises_email_and_returns_token(client) -> None:
    response = client.post("/api/v1/auth/register", json=VALID)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0
    assert body["user"]["email"] == "user@example.com"

    me = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["email"] == "user@example.com"
    assert me.json()["created_at"]


def test_duplicate_email_conflicts_case_insensitively(client) -> None:
    assert client.post("/api/v1/auth/register", json=VALID).status_code == 201
    duplicate = client.post(
        "/api/v1/auth/register",
        json={"email": "user@example.com", "password": "AnotherPass123!"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "email_taken"


def test_invalid_email_and_weak_password_are_rejected(client) -> None:
    bad_email = client.post(
        "/api/v1/auth/register", json={"email": "not-an-email", "password": "StrongPass123!"}
    )
    assert bad_email.status_code == 422
    assert bad_email.json()["error"]["code"] == "validation_error"

    weak = client.post(
        "/api/v1/auth/register", json={"email": "x@example.com", "password": "aaaaaaaaaaaa"}
    )
    assert weak.status_code == 422
    assert weak.json()["error"]["code"] == "weak_password"

    # Rejected input must not be echoed back (it can contain passwords).
    assert "aaaaaaaaaaaa" not in weak.text


def test_login_logout_and_token_revocation(client) -> None:
    client.post("/api/v1/auth/register", json=VALID)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": "StrongPass123!"},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 200

    revoked = client.get("/api/v1/auth/me", headers=headers)
    assert revoked.status_code == 401
    assert revoked.json()["error"]["code"] == "token_revoked"


def test_wrong_credentials_and_missing_token(client) -> None:
    client.post("/api/v1/auth/register", json=VALID)
    wrong = client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": "WrongPassword1!"},
    )
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "invalid_credentials"

    unknown = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "StrongPass123!"},
    )
    assert unknown.status_code == 401
    assert unknown.json()["error"]["code"] == "invalid_credentials"

    missing = client.get("/api/v1/sessions")
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "missing_token"

    malformed = client.get(
        "/api/v1/sessions", headers={"Authorization": "Bearer not-a-jwt"}
    )
    assert malformed.status_code == 401
