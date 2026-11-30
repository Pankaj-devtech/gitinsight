"""GitHub REST API client (public repositories, optional token for rate limits).

Only the configured GitHub API host is contacted. No user-supplied host is ever fetched, which
removes SSRF risk from PR and repository metadata lookups.
"""

from __future__ import annotations

import logging

import httpx

from app.config import get_settings
from app.core.errors import UpstreamError
from app.services.security.urls import RepoRef

logger = logging.getLogger("gitinsight.github")


class GitHubClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.base = self.settings.github_api_url.rstrip("/")

    def _request(self, method: str, path: str, *, json: dict | None = None) -> httpx.Response:
        try:
            with httpx.Client(timeout=self.settings.github_api_timeout_seconds) as client:
                return client.request(
                    method,
                    f"{self.base}{path}",
                    headers=self.settings.github_headers(),
                    json=json,
                )
        except httpx.HTTPError as exc:
            raise UpstreamError(
                "Could not reach the GitHub API. Try again shortly.", code="github_unreachable"
            ) from exc

    def repo_metadata(self, ref: RepoRef) -> dict | None:
        """Best-effort preflight. Returns None when the API is unavailable/rate-limited."""
        try:
            response = self._request("GET", f"/repos/{ref.owner}/{ref.name}")
        except UpstreamError:
            return None
        if response.status_code == 404:
            return {"private": False, "missing": True}
        if response.status_code in (403, 429):
            logger.warning("GitHub API rate limited during preflight; continuing with clone limits")
            return None
        if response.status_code >= 400:
            return None
        try:
            return response.json()
        except ValueError:
            return None

    def get_pull_request(self, ref: RepoRef, number: int) -> dict:
        response = self._request("GET", f"/repos/{ref.owner}/{ref.name}/pulls/{number}")
        if response.status_code == 404:
            raise UpstreamError("Pull request not found (or the repository is private).", code="pr_not_found")
        if response.status_code in (403, 429):
            raise UpstreamError(
                "GitHub API rate limit reached. Configure GITHUB_TOKEN or try later.",
                code="github_rate_limited",
            )
        if response.status_code >= 400:
            raise UpstreamError("GitHub API returned an error while fetching the pull request.")
        return response.json()

    def get_pull_request_files(self, ref: RepoRef, number: int, *, max_files: int = 300) -> list[dict]:
        files: list[dict] = []
        page = 1
        while len(files) < max_files and page <= 3:
            response = self._request(
                "GET",
                f"/repos/{ref.owner}/{ref.name}/pulls/{number}/files"
                f"?per_page=100&page={page}",
            )
            if response.status_code >= 400:
                raise UpstreamError("GitHub API returned an error while fetching PR files.")
            batch = response.json()
            if not isinstance(batch, list) or not batch:
                break
            files.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        return files[:max_files]

    def post_issue_comment(self, ref: RepoRef, number: int, body: str) -> dict:
        if not self.settings.github_token:
            raise UpstreamError(
                "GITHUB_TOKEN is not configured on the server; comment posting is disabled.",
                code="github_token_missing",
            )
        response = self._request(
            "POST",
            f"/repos/{ref.owner}/{ref.name}/issues/{number}/comments",
            json={"body": body},
        )
        if response.status_code >= 400:
            raise UpstreamError("GitHub rejected the review comment.")
        return response.json()
