"""Strict validation of repository URLs, branches and commits.

Only public `https://github.com/<owner>/<repo>` URLs are accepted. This removes the SSRF and
local-path attack surface of passing arbitrary strings to `git clone`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlparse

from app.core.errors import ValidationError

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/\-]{1,255}$")
_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")

_RESERVED_REPO_NAMES = {".", "..", ".git"}
_ALLOWED_HOSTS = {"github.com", "www.github.com"}


@dataclass(frozen=True)
class RepoRef:
    owner: str
    name: str
    canonical_url: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"


def validate_repo_url(raw: str) -> RepoRef:
    if not isinstance(raw, str):
        raise ValidationError("Repository URL must be a string.")
    url = raw.strip()
    if not url:
        raise ValidationError("Repository URL is required.")
    if len(url) > 300:
        raise ValidationError("Repository URL is too long.")
    if any(ch in url for ch in ("\x00", "\n", "\r", "\t", " ")):
        raise ValidationError("Repository URL contains invalid characters.")

    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValidationError("Only https:// GitHub URLs are supported.")
    if parsed.username or parsed.password:
        raise ValidationError("Credentials must not be embedded in the repository URL.")
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_HOSTS:
        raise ValidationError("Only github.com repositories are supported.")
    if parsed.port is not None:
        raise ValidationError("Custom ports are not allowed.")
    if parsed.query or parsed.fragment:
        raise ValidationError("Query strings and fragments are not allowed in a repository URL.")

    segments = [unquote(segment) for segment in parsed.path.split("/") if segment]
    if len(segments) != 2:
        raise ValidationError("URL must look like https://github.com/owner/repository.")
    owner, name = segments
    if name.lower().endswith(".git"):
        name = name[:-4]

    if not _OWNER_RE.match(owner):
        raise ValidationError("Invalid GitHub owner name.")
    if (
        not _REPO_RE.match(name)
        or name in _RESERVED_REPO_NAMES
        or name.startswith("-")
        or name.endswith(".")
    ):
        raise ValidationError("Invalid GitHub repository name.")
    if ".." in name:
        raise ValidationError("Invalid GitHub repository name.")

    canonical = f"https://github.com/{owner}/{name}"
    return RepoRef(owner=owner, name=name, canonical_url=canonical)


def validate_branch(branch: str | None) -> str | None:
    if branch is None:
        return None
    value = branch.strip()
    if not value:
        return None
    if len(value) > 255:
        raise ValidationError("Branch name is too long.")
    if not _BRANCH_RE.match(value):
        raise ValidationError("Branch name contains unsupported characters.")
    if (
        value.startswith("-")
        or value.startswith("/")
        or value.endswith("/")
        or "//" in value
        or ".." in value
        or "@{" in value
        or value.endswith(".lock")
        or any(ch in value for ch in "~^:?*[\\")
    ):
        raise ValidationError("Invalid branch name.")
    return value


def validate_commit_sha(sha: str) -> str:
    value = (sha or "").strip()
    if not _SHA_RE.match(value):
        raise ValidationError("Commit must be a hexadecimal SHA (7-40 characters).")
    return value.lower()


def validate_pr_number(number: int) -> int:
    if not isinstance(number, int) or number < 1 or number > 1_000_000:
        raise ValidationError("Pull request number is out of range.")
    return number
