"""Typed HTTP client for the GitInsight v2 API.

The frontend never talks to GitHub, LLMs or the database directly: every request goes through the
backend, which owns authentication, temporary repository sessions and all retrieval.
"""

from __future__ import annotations

import os
from typing import Any

import requests

DEFAULT_TIMEOUT = 30
CHAT_TIMEOUT = 150
ANALYSIS_TIMEOUT = 240


class ApiError(Exception):
    """A user-presentable API failure."""

    def __init__(self, message: str, *, status_code: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code

    @property
    def is_auth_error(self) -> bool:
        return self.status_code == 401

    @property
    def is_expired(self) -> bool:
        return self.status_code == 410 or self.code == "session_expired"


def default_base_url() -> str:
    return os.getenv("GITINSIGHT_API_URL", "http://127.0.0.1:8010").rstrip("/")


class GitInsightClient:
    def __init__(self, base_url: str | None = None, token: str | None = None) -> None:
        self.base_url = (base_url or default_base_url()).rstrip("/")
        self.token = token

    # --- transport -----------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict | None = None,
        params: dict | None = None,
        timeout: int = DEFAULT_TIMEOUT,
        auth: bool = True,
    ) -> Any:
        headers = {"Accept": "application/json"}
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            response = requests.request(
                method,
                f"{self.base_url}{path}",
                json=json,
                params=params,
                headers=headers,
                timeout=timeout,
            )
        except requests.exceptions.Timeout as exc:
            raise ApiError(
                "The backend took too long to respond. Try again or reduce the repository size."
            ) from exc
        except requests.RequestException as exc:
            raise ApiError(
                f"Could not reach the GitInsight backend at {self.base_url}. "
                "Check that the API is running and the URL is correct."
            ) from exc

        if response.status_code >= 400:
            code = None
            message = f"Request failed ({response.status_code})."
            try:
                payload = response.json()
            except ValueError:
                payload = None
            if isinstance(payload, dict):
                error = payload.get("error")
                if isinstance(error, dict):
                    code = error.get("code")
                    message = error.get("message") or message
                elif payload.get("detail"):
                    message = str(payload["detail"])
            raise ApiError(message, status_code=response.status_code, code=code)

        if response.status_code == 204 or not response.content:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise ApiError("The backend returned an unexpected response.") from exc

    def _get(self, path: str, **kwargs: Any) -> Any:
        return self._request("GET", path, **kwargs)

    def _post(self, path: str, **kwargs: Any) -> Any:
        return self._request("POST", path, **kwargs)

    # --- auth ----------------------------------------------------------
    def register(self, email: str, password: str) -> dict:
        return self._post(
            "/api/v1/auth/register",
            json={"email": email, "password": password},
            auth=False,
        )

    def login(self, email: str, password: str) -> dict:
        return self._post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
            auth=False,
        )

    def me(self) -> dict:
        return self._get("/api/v1/auth/me")

    def logout(self) -> dict:
        return self._post("/api/v1/auth/logout")

    # --- system --------------------------------------------------------
    def capabilities(self) -> dict:
        return self._get("/api/v1/system/capabilities", auth=False)

    def system_health(self) -> dict:
        return self._get("/api/v1/system/health", auth=False)

    def metrics(self) -> dict:
        return self._get("/api/v1/system/metrics")

    # --- sessions ------------------------------------------------------
    def list_sessions(self) -> dict:
        return self._get("/api/v1/sessions")

    def create_session(self, repo_url: str, branch: str | None = None) -> dict:
        payload: dict = {"repo_url": repo_url}
        if branch:
            payload["branch"] = branch
        return self._post("/api/v1/sessions", json=payload)

    def get_session(self, session_id: str) -> dict:
        return self._get(f"/api/v1/sessions/{session_id}")

    def delete_session(self, session_id: str) -> dict:
        return self._request("DELETE", f"/api/v1/sessions/{session_id}")

    # --- chat ----------------------------------------------------------
    def chat(self, session_id: str, question: str, history: list[dict]) -> dict:
        return self._post(
            f"/api/v1/sessions/{session_id}/chat",
            json={"question": question, "history": history},
            timeout=CHAT_TIMEOUT,
        )

    # --- explorer ------------------------------------------------------
    def overview(self, session_id: str) -> dict:
        return self._get(f"/api/v1/sessions/{session_id}/overview")

    def files(
        self,
        session_id: str,
        *,
        query: str | None = None,
        language: str | None = None,
        limit: int = 200,
    ) -> dict:
        params: dict[str, Any] = {"limit": limit}
        if query:
            params["q"] = query
        if language:
            params["language"] = language
        return self._get(f"/api/v1/sessions/{session_id}/files", params=params)

    def file_content(self, session_id: str, path: str) -> dict:
        return self._get(
            f"/api/v1/sessions/{session_id}/files/content",
            params={"path": path},
        )

    def symbols(self, session_id: str, query: str) -> dict:
        return self._get(
            f"/api/v1/sessions/{session_id}/symbols", params={"q": query}
        )

    def graph(self, session_id: str, max_nodes: int = 150) -> dict:
        return self._get(
            f"/api/v1/sessions/{session_id}/graph", params={"max_nodes": max_nodes}
        )

    def commits(self, session_id: str, limit: int = 25) -> list[dict]:
        return self._get(
            f"/api/v1/sessions/{session_id}/commits", params={"limit": limit}
        )

    # --- analysis ------------------------------------------------------
    def impact(self, session_id: str, commit_sha: str) -> dict:
        return self._post(
            f"/api/v1/sessions/{session_id}/impact",
            json={"commit_sha": commit_sha},
            timeout=ANALYSIS_TIMEOUT,
        )

    def health(self, session_id: str, *, refresh: bool = False) -> dict:
        return self._post(
            f"/api/v1/sessions/{session_id}/health",
            json={"refresh": refresh},
            timeout=ANALYSIS_TIMEOUT,
        )

    def review_pull_request(self, session_id: str, number: int) -> dict:
        return self._post(
            f"/api/v1/sessions/{session_id}/pull-requests/{number}/review",
            timeout=ANALYSIS_TIMEOUT,
        )

    def comment_on_pull_request(self, session_id: str, number: int, comment: str) -> dict:
        return self._post(
            f"/api/v1/sessions/{session_id}/pull-requests/{number}/comment",
            json={"comment": comment, "confirm": True},
            timeout=DEFAULT_TIMEOUT,
        )
