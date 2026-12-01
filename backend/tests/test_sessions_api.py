"""End-to-end API behaviour with a mocked clone (no network).

Covers session creation/limits, ownership isolation, explorer endpoints, grounded chat, commit
impact, code health and PR review.
"""

from __future__ import annotations

import time

import pytest

from app.services.git_ops.github_api import GitHubClient

TERMINAL = {"ready", "failed"}


def wait_for(client, headers: dict[str, str], session_id: str, *, timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    payload: dict = {}
    while time.time() < deadline:
        response = client.get(f"/api/v1/sessions/{session_id}", headers=headers)
        assert response.status_code == 200, response.text
        payload = response.json()
        if payload["status"] in TERMINAL:
            return payload
        time.sleep(0.1)
    pytest.fail(f"session did not finish indexing: {payload}")


def ready_session(client, headers: dict[str, str], clone_override) -> dict:  # noqa: ANN001
    response = client.post(
        "/api/v1/sessions",
        json={"repo_url": "https://github.com/example/sample", "branch": "main"},
        headers=headers,
    )
    assert response.status_code == 202, response.text
    payload = wait_for(client, headers, response.json()["id"])
    assert payload["status"] == "ready", payload
    return payload


@pytest.fixture()
def session_payload(client, auth_headers, clone_override) -> dict:
    return ready_session(client, auth_headers, clone_override)


def test_create_rejects_invalid_urls_and_requires_auth(client, auth_headers) -> None:
    bad = client.post(
        "/api/v1/sessions",
        json={"repo_url": "https://gitlab.com/a/b"},
        headers=auth_headers,
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "validation_error"

    unauth = client.post(
        "/api/v1/sessions", json={"repo_url": "https://github.com/a/b"}
    )
    assert unauth.status_code == 401


def test_create_session_and_index_succeeds(client, auth_headers, session_payload) -> None:
    payload = session_payload
    assert payload["repository"]["slug"] == "example/sample"
    assert payload["stats"]["chunks"] > 0
    assert payload["stats"]["file_count"] > 0
    assert payload["stats"]["embedding"]["backend"] == "hashing"
    assert payload["stats"]["vector_store"] == "numpy"
    assert payload["progress"] == 100
    assert payload["expires_at"] and payload["max_expires_at"]

    overview = client.get(
        f"/api/v1/sessions/{payload['id']}/overview", headers=auth_headers
    )
    assert overview.status_code == 200, overview.text
    body = overview.json()
    assert body["repository"]["slug"] == "example/sample"
    assert body["graph"]["nodes"] > 0
    assert body["graph"]["edges"] > 0
    assert body["languages"].get("python", 0) >= 3


def test_explorer_files_symbols_graph_commits(
    client, auth_headers, session_payload, sample_repo
) -> None:
    session_id = session_payload["id"]
    base = f"/api/v1/sessions/{session_id}"

    files = client.get(f"{base}/files", headers=auth_headers).json()
    paths = {entry["path"] for entry in files["files"]}
    assert "pkg/auth.py" in paths
    assert "README.md" in paths
    # Sensitive and binary files are never indexed.
    assert ".env" not in paths
    assert "binary.bin" not in paths

    content = client.get(
        f"{base}/files/content", params={"path": "pkg/auth.py"}, headers=auth_headers
    )
    assert content.status_code == 200
    assert "hash_password" in content.json()["content"]

    traversal = client.get(
        f"{base}/files/content", params={"path": "../secrets.txt"}, headers=auth_headers
    )
    assert traversal.status_code == 404

    symbols = client.get(
        f"{base}/symbols", params={"q": "hash_password"}, headers=auth_headers
    ).json()
    assert symbols["total"] >= 1
    assert any(item["name"] == "hash_password" for item in symbols["symbols"])

    graph = client.get(f"{base}/graph", params={"max_nodes": 50}, headers=auth_headers)
    assert graph.status_code == 200
    assert graph.json()["summary"]["nodes"] > 0

    commits = client.get(f"{base}/commits", headers=auth_headers).json()
    assert len(commits) == 2
    assert commits[0]["sha"] in sample_repo.commits
    assert commits[0]["summary"]


def test_chat_is_grounded_with_citations(client, auth_headers, session_payload) -> None:
    response = client.post(
        f"/api/v1/sessions/{session_payload['id']}/chat",
        json={"question": "How are passwords hashed and verified?", "history": []},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["grounded"] is True
    assert body["provider"] == "extractive"
    assert body["citations"]
    citation = body["citations"][0]
    for key in ("marker", "file_path", "start_line", "end_line", "preview"):
        assert key in citation
    assert body["retrieval_mode"] in {
        "hybrid",
        "hybrid+lexical_rerank",
        "hybrid+rerank",
    }
    assert body["answer"].strip()

    # Follow-up history is accepted.
    follow_up = client.post(
        f"/api/v1/sessions/{session_payload['id']}/chat",
        json={
            "question": "Where is AuthService defined?",
            "history": [
                {"role": "user", "content": "How are passwords hashed?"},
                {"role": "assistant", "content": body["answer"][:200]},
            ],
        },
        headers=auth_headers,
    )
    assert follow_up.status_code == 200


def test_commit_impact_and_health(client, auth_headers, session_payload, sample_repo) -> None:
    session_id = session_payload["id"]
    impact = client.post(
        f"/api/v1/sessions/{session_id}/impact",
        json={"commit_sha": sample_repo.commits[1]},
        headers=auth_headers,
    )
    assert impact.status_code == 200, impact.text
    body = impact.json()
    assert body["commit"]["sha"] == sample_repo.commits[1]
    assert any(entry["path"] == "pkg/auth.py" for entry in body["changed_files"])

    invalid = client.post(
        f"/api/v1/sessions/{session_id}/impact",
        json={"commit_sha": "not-a-sha"},
        headers=auth_headers,
    )
    assert invalid.status_code == 422

    health = client.post(
        f"/api/v1/sessions/{session_id}/health",
        json={"refresh": True},
        headers=auth_headers,
    )
    assert health.status_code == 200, health.text
    report = health.json()
    assert "summary" in report
    assert report["summary"]["source_files"] >= 3
    assert "severity_counts" in report
    assert "tools" in report
    first_generated_at = report["generated_at"]

    cached = client.post(f"/api/v1/sessions/{session_id}/health", headers=auth_headers)
    assert cached.status_code == 200
    assert cached.json()["generated_at"] == first_generated_at


def test_pr_review_uses_static_rules_and_degrades_without_llm(
    client, auth_headers, session_payload, monkeypatch
) -> None:
    patch = (
        "@@ -1,3 +1,6 @@\n"
        " import hashlib\n"
        "+def run(payload):\n"
        "+    return eval(payload)\n"
        "+API_KEY = 'abcdefghijklmnop1234567890'\n"
    )

    def fake_pr(self, ref, number):  # noqa: ANN001
        return {
            "number": number,
            "title": "Add unsafe helper",
            "user": {"login": "octocat"},
            "state": "open",
            "draft": False,
            "html_url": "https://github.com/example/sample/pull/1",
            "base": {"ref": "main"},
            "head": {"ref": "feature", "repo": {"full_name": "example/sample"}},
            "additions": 3,
            "deletions": 0,
            "changed_files": 1,
        }

    def fake_files(self, ref, number, *, max_files=300):  # noqa: ANN001
        return [
            {
                "filename": "pkg/auth.py",
                "status": "modified",
                "additions": 3,
                "deletions": 0,
                "patch": patch,
            }
        ]

    monkeypatch.setattr(GitHubClient, "get_pull_request", fake_pr)
    monkeypatch.setattr(GitHubClient, "get_pull_request_files", fake_files)

    response = client.post(
        f"/api/v1/sessions/{session_payload['id']}/pull-requests/1/review",
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["pull_request"]["number"] == 1
    assert body["provider"] == "extractive"
    assert body["counts"]["high"] >= 1
    rules = {finding["rule"] for finding in body["findings"]}
    assert "S001" in rules
    assert "S010" in rules
    assert any(finding["category"] == "security" for finding in body["findings"])
    assert any("static diff checks" in warning for warning in body["warnings"])
    assert body["posting"]["enabled"] is False


def test_pr_comment_posting_requires_token_and_confirmation(
    client, auth_headers, session_payload
) -> None:
    url = f"/api/v1/sessions/{session_payload['id']}/pull-requests/1/comment"
    response = client.post(
        url,
        json={"comment": "Automated review summary from GitInsight.", "confirm": True},
        headers=auth_headers,
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "posting_disabled"


def test_other_users_cannot_access_a_session(client, auth_headers, session_payload) -> None:
    other = client.post(
        "/api/v1/auth/register",
        json={"email": "other@example.com", "password": "StrongPass123!"},
    )
    other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
    session_id = session_payload["id"]

    for path in ("", "/overview", "/files", "/commits"):
        response = client.get(f"/api/v1/sessions/{session_id}{path}", headers=other_headers)
        assert response.status_code == 404, (path, response.status_code)

    bad_chat = client.post(
        f"/api/v1/sessions/{session_id}/chat",
        json={"question": "hi", "history": []},
        headers=other_headers,
    )
    assert bad_chat.status_code == 404

    listing = client.get("/api/v1/sessions", headers=other_headers).json()
    assert listing["sessions"] == []


def test_terminate_then_expired(client, auth_headers, session_payload) -> None:
    session_id = session_payload["id"]
    deleted = client.delete(f"/api/v1/sessions/{session_id}", headers=auth_headers)
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "expired"
    assert deleted.json()["cleanup_reason"] == "user_terminated"

    after = client.get(f"/api/v1/sessions/{session_id}", headers=auth_headers)
    assert after.status_code == 410
    assert after.json()["error"]["code"] == "session_expired"

    chat = client.post(
        f"/api/v1/sessions/{session_id}/chat",
        json={"question": "hi", "history": []},
        headers=auth_headers,
    )
    assert chat.status_code == 410


def test_active_session_limit(client, auth_headers, clone_override) -> None:
    for _ in range(2):
        response = client.post(
            "/api/v1/sessions",
            json={"repo_url": "https://github.com/example/sample"},
            headers=auth_headers,
        )
        assert response.status_code == 202, response.text

    third = client.post(
        "/api/v1/sessions",
        json={"repo_url": "https://github.com/example/sample"},
        headers=auth_headers,
    )
    assert third.status_code == 409
    assert third.json()["error"]["code"] == "too_many_active_sessions"


def test_system_capabilities_and_metrics(client, auth_headers) -> None:
    capabilities = client.get("/api/v1/system/capabilities").json()
    assert capabilities["llm"]["active"] == "extractive"
    assert capabilities["llm"]["ai_enabled"] is False
    assert capabilities["privacy"]["code_persisted"] is False
    assert "hybrid_retrieval" in capabilities["features"]
    assert capabilities["limits"]["max_repo_size_mb"] > 0

    metrics = client.get("/api/v1/system/metrics", headers=auth_headers).json()
    assert "process" in metrics
    assert metrics["user_sessions"]["total"] >= 0

    health = client.get("/api/v1/system/health").json()
    assert health["checks"]["database"]["ok"] is True

    assert client.get("/api/v1/system/metrics").status_code == 401
