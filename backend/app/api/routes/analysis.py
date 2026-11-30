"""Change impact, code health and pull request review endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.deps import get_owned_session, require_ready
from app.core.errors import ConflictError
from app.core.rate_limit import user_rate_limit
from app.db.models import RepoSession, User
from app.db.session import get_db
from app.models.schemas import (
    HealthRequest,
    ImpactRequest,
    PullRequestCommentRequest,
)
from app.services.analysis.health import run_health_analysis
from app.services.analysis.impact import analyze_commit
from app.services.analysis.pr_review import analyze_pull_request
from app.services.git_ops.github_api import GitHubClient
from app.services.security.urls import RepoRef, validate_commit_sha, validate_pr_number
from app.services.sessions.access import load_index

router = APIRouter(prefix="/sessions", tags=["analysis"])

_analysis_limit = user_rate_limit("rate_limit_analysis_per_minute")


@router.post("/{session_id}/impact")
def impact(
    payload: ImpactRequest,
    repo_session: RepoSession = Depends(get_owned_session),
    _user: User = Depends(_analysis_limit),
    db: Session = Depends(get_db),
) -> dict:
    require_ready(repo_session)
    index = load_index(db, repo_session)
    sha = validate_commit_sha(payload.commit_sha)
    return analyze_commit(index.repo_root, index.parsed, index.graph, sha)


@router.post("/{session_id}/health")
def health(
    payload: HealthRequest | None = None,
    repo_session: RepoSession = Depends(get_owned_session),
    _user: User = Depends(_analysis_limit),
    db: Session = Depends(get_db),
) -> dict:
    require_ready(repo_session)
    index = load_index(db, repo_session)
    force = bool(payload and payload.refresh)
    return run_health_analysis(index, force=force)


@router.post("/{session_id}/pull-requests/{number}/review")
def review_pull_request(
    number: int,
    repo_session: RepoSession = Depends(get_owned_session),
    _user: User = Depends(_analysis_limit),
    db: Session = Depends(get_db),
) -> dict:
    require_ready(repo_session)
    pr_number = validate_pr_number(number)
    index = load_index(db, repo_session)
    return analyze_pull_request(index, pr_number=pr_number)


@router.post("/{session_id}/pull-requests/{number}/comment")
def comment_on_pull_request(
    number: int,
    payload: PullRequestCommentRequest,
    repo_session: RepoSession = Depends(get_owned_session),
    _user: User = Depends(_analysis_limit),
    db: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    if not settings.github_token or not settings.allow_pr_comment_posting:
        raise ConflictError(
            "PR comment posting is disabled on this deployment.",
            code="posting_disabled",
        )
    if not payload.confirm:
        raise ConflictError(
            "Comment posting must be explicitly confirmed.", code="confirmation_required"
        )
    require_ready(repo_session)
    pr_number = validate_pr_number(number)
    index = load_index(db, repo_session)
    ref = RepoRef(
        owner=index.repo_owner, name=index.repo_name, canonical_url=index.repo_url
    )
    body = (
        payload.comment.strip()
        + "\n\n---\n_Generated with GitInsight (AI-assisted review). "
        "This is not an approval or a merge decision._"
    )
    result = GitHubClient().post_issue_comment(ref, pr_number, body)
    return {
        "posted": True,
        "comment_id": result.get("id"),
        "html_url": result.get("html_url"),
    }
