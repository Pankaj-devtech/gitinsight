"""Git operations: clone, commit listing and diff extraction.

GitPython is invoked with an argv list (no shell), terminal prompts disabled, a hard timeout,
depth 1 and no submodules. Repository code is never executed.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from git import NULL_TREE, Repo
from git.exc import GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from app.config import get_settings
from app.core.errors import RepositoryError
from app.services.git_ops.github_api import GitHubClient
from app.services.security.paths import directory_size_bytes
from app.services.security.urls import RepoRef

logger = logging.getLogger("gitinsight.git")


class CloneTimeout(Exception):
    pass


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "echo",
            "GCM_INTERACTIVE": "never",
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    )
    return env


def _friendly_clone_error(exc: Exception) -> str:
    if isinstance(exc, GitCommandError):
        stderr = (exc.stderr or "").lower()
        if "not found" in stderr or "repository not found" in stderr:
            return (
                "Repository not found. Check the URL; GitInsight only supports public "
                "GitHub repositories."
            )
        if "remote branch" in stderr and "not found" in stderr:
            return "The selected branch does not exist in this repository."
        if "could not resolve host" in stderr or "unable to access" in stderr:
            return "Network error while cloning from GitHub. Try again shortly."
        if "authentication" in stderr or "prompt" in stderr or "403" in stderr:
            return "This repository requires authentication or is private."
        if "rpc failed" in stderr or "early eof" in stderr or "timed out" in stderr:
            return "The clone failed or timed out. The repository may be too large."
        if "too large" in stderr or "exceeds" in stderr:
            return "The repository is too large for the free processing limits."
    if isinstance(exc, CloneTimeout):
        return "Cloning took too long and was cancelled. Try a smaller repository."
    return "Could not clone the repository. Check the URL and try again."


def preflight_repository(ref: RepoRef) -> dict | None:
    """Reject obviously private/oversized repositories before cloning when possible."""
    settings = get_settings()
    metadata = GitHubClient().repo_metadata(ref)
    if not metadata:
        return None
    if metadata.get("missing"):
        raise RepositoryError("Repository not found on GitHub.", code="repo_not_found")
    if metadata.get("private"):
        raise RepositoryError(
            "Private repositories are not supported. Only public repositories can be analyzed.",
            code="private_repo",
        )
    if metadata.get("disabled"):
        raise RepositoryError("This GitHub repository is disabled.", code="repo_disabled")
    size_kb = metadata.get("size") or 0
    if isinstance(size_kb, (int, float)) and size_kb > settings.max_repo_size_mb * 1024:
        raise RepositoryError(
            f"Repository is approximately {int(size_kb / 1024)} MB, which exceeds the "
            f"{settings.max_repo_size_mb} MB limit.",
            code="repo_too_large",
        )
    return metadata


@dataclass
class CloneResult:
    repo_root: Path
    commit_sha: str
    default_branch: str | None
    size_bytes: int
    file_count: int
    metadata: dict | None


def clone_repository(
    ref: RepoRef,
    destination: Path,
    *,
    branch: str | None = None,
    preflight: bool = True,
) -> CloneResult:
    settings = get_settings()
    metadata = preflight_repository(ref) if preflight else None
    destination.parent.mkdir(parents=True, exist_ok=True)

    kwargs = {
        "depth": 1,
        "single_branch": True,
        "kill_after_timeout": settings.clone_timeout_seconds,
        "env": _git_env(),
        "multi_options": [
            "--no-tags",
            "--no-recurse-submodules",
            "--config", "http.lowSpeedLimit=1000",
            "--config", "http.lowSpeedTime=30",
        ],
    }
    if branch:
        kwargs["branch"] = branch

    try:
        Repo.clone_from(ref.canonical_url, str(destination), **kwargs)
    except Exception as exc:
        logger.warning("clone failed for %s: %s", ref.slug, type(exc).__name__)
        if "timed out" in str(exc).lower() or "timeout" in str(exc).lower():
            raise RepositoryError(_friendly_clone_error(CloneTimeout()), code="clone_timeout") from exc
        raise RepositoryError(_friendly_clone_error(exc), code="clone_failed") from exc

    try:
        repo = Repo(destination)
        commit_sha = repo.head.commit.hexsha
        active_branch = repo.active_branch.name if not repo.head.is_detached else None
    except (InvalidGitRepositoryError, NoSuchPathError, ValueError) as exc:
        raise RepositoryError("The cloned directory is not a valid Git repository.") from exc

    size_bytes, file_count = directory_size_bytes(destination)
    if size_bytes > settings.max_repo_size_mb * 1024 * 1024:
        raise RepositoryError(
            f"Cloned repository is {size_bytes // (1024 * 1024)} MB, above the "
            f"{settings.max_repo_size_mb} MB limit.",
            code="repo_too_large",
        )
    return CloneResult(
        repo_root=destination,
        commit_sha=commit_sha,
        default_branch=active_branch,
        size_bytes=size_bytes,
        file_count=file_count,
        metadata=metadata,
    )


def open_repository(root: Path) -> Repo:
    try:
        return Repo(root)
    except (InvalidGitRepositoryError, NoSuchPathError) as exc:
        raise RepositoryError("Repository workspace is unavailable.") from exc


def list_commits(root: Path, *, limit: int = 25) -> list[dict]:
    repo = open_repository(root)
    commits = []
    for commit in repo.iter_commits(max_count=min(limit, 100)):
        commits.append(
            {
                "sha": commit.hexsha,
                "short_sha": commit.hexsha[:8],
                "summary": commit.summary,
                "author": commit.author.name,
                "authored_at": commit.authored_datetime.isoformat(),
                "parents": [parent.hexsha for parent in commit.parents],
                "files_changed": None,
            }
        )
    return commits


def changed_files_for_commit(root: Path, sha: str) -> tuple[list[dict], str]:
    """Return changed files and the unified diff text, bounded by MAX_DIFF_BYTES."""
    settings = get_settings()
    repo = open_repository(root)
    try:
        commit = repo.commit(sha)
    except Exception as exc:
        raise RepositoryError("Commit not found in this repository.", code="commit_not_found") from exc

    parent = commit.parents[0] if commit.parents else None
    try:
        if parent is None:
            # Root commit: diff against the empty tree.
            diff_text = repo.git.show(
                "--format=", "--no-color", "--unified=3", commit.hexsha
            )
            diffs = commit.diff(NULL_TREE, create_patch=True)
        else:
            diff_text = repo.git.diff(
                parent.hexsha, commit.hexsha, "--unified=3", "--no-color"
            )
            diffs = parent.diff(commit, create_patch=True)
    except Exception as exc:
        raise RepositoryError("Could not extract the commit diff.") from exc
    diff_text = (diff_text or "")[: settings.max_diff_bytes]

    changed: list[dict] = []
    for diff in diffs:
        path = diff.b_path or diff.a_path
        if not path:
            continue
        change_type = "modified"
        if diff.new_file:
            change_type = "added"
        elif diff.deleted_file:
            change_type = "deleted"
        elif diff.renamed_file:
            change_type = "renamed"
        patch = None
        raw = diff.diff
        if isinstance(raw, bytes):
            patch = raw.decode("utf-8", "replace")
        elif isinstance(raw, str):
            patch = raw
        changed.append(
            {
                "path": path.replace("\\", "/"),
                "old_path": (diff.a_path or path).replace("\\", "/"),
                "change_type": change_type,
                "patch": (patch or "")[:120_000],
            }
        )
    return changed, diff_text or ""
