"""Tests for strict repository URL / branch / SHA validation (SSRF surface)."""

from __future__ import annotations

import pytest

from app.core.errors import ValidationError
from app.services.security.urls import (
    validate_branch,
    validate_commit_sha,
    validate_pr_number,
    validate_repo_url,
)


@pytest.mark.parametrize(
    "raw,owner,name",
    [
        ("https://github.com/octocat/Hello-World", "octocat", "Hello-World"),
        ("https://github.com/octocat/Hello-World.git", "octocat", "Hello-World"),
        ("  https://www.github.com/a/b  ", "a", "b"),
        ("https://github.com/owner/repo.name", "owner", "repo.name"),
    ],
)
def test_valid_repo_urls(raw: str, owner: str, name: str) -> None:
    ref = validate_repo_url(raw)
    assert ref.owner == owner
    assert ref.name == name
    assert ref.canonical_url == f"https://github.com/{owner}/{name}"


@pytest.mark.parametrize(
    "raw",
    [
        "http://github.com/a/b",
        "git://github.com/a/b",
        "https://gitlab.com/a/b",
        "https://github.com.evil.com/a/b",
        "https://github.com:8443/a/b",
        "https://user:pass@github.com/a/b",
        "https://github.com/a/b?x=1",
        "https://github.com/a/b#frag",
        "https://github.com/a",
        "https://github.com/a/b/c",
        "https://github.com/../b",
        "https://github.com/a/..",
        "https://github.com/a/b c",
        "file:///etc/passwd",
        "C:\\repos\\x",
        "ssh://github.com/a/b",
        "",
    ],
)
def test_invalid_repo_urls(raw: str) -> None:
    with pytest.raises(ValidationError):
        validate_repo_url(raw)


@pytest.mark.parametrize(
    "branch", [None, "", "main", "feature/x-1.2", "release_2024"]
)
def test_valid_branches(branch: str | None) -> None:
    expected = None if branch is None else (branch.strip() or None)
    assert validate_branch(branch) == expected


@pytest.mark.parametrize(
    "branch",
    ["-x", "/x", "x/", "a//b", "a..b", "a@{b", "x.lock", "bad~1", "bad?", "bad*", "bad[1", "a b"],
)
def test_invalid_branches(branch: str) -> None:
    with pytest.raises(ValidationError):
        validate_branch(branch)


def test_commit_sha_validation() -> None:
    assert validate_commit_sha("ABCDEF1") == "abcdef1"
    for bad in ["abc", "zzzzzzz", "1" * 41, "abc def"]:
        with pytest.raises(ValidationError):
            validate_commit_sha(bad)


def test_pr_number_validation() -> None:
    assert validate_pr_number(1) == 1
    for bad in [0, -1, 1_000_001]:
        with pytest.raises(ValidationError):
            validate_pr_number(bad)
