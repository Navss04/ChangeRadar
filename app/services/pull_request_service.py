"""Pull Request Service for ChangeRadar (Phase 19.2).

Orchestrates GitHub PR metadata retrieval, state synchronization (open, closed, merged),
head SHA change detection, and repository-isolated storage.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.exceptions import ChangeRadarException, RepositoryNotFoundError
from app.models.pull_request import PullRequest
from app.models.repository import Repository
from app.services.github_client import GitHubClient, get_github_client
from app.services.github_service import parse_repo_info

logger = logging.getLogger(__name__)


def _parse_github_datetime(dt_str: Optional[str]) -> Optional[datetime]:
    """Parse ISO 8601 datetime strings from GitHub API safely."""
    if not dt_str:
        return None
    try:
        # Normalize trailing 'Z' to '+00:00' for Python 3.11 compatibility
        clean_str = dt_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean_str)
        # Store as naive UTC in database
        return dt.replace(tzinfo=None)
    except Exception:
        return None


def _resolve_repo_coordinates(repo: Repository) -> Tuple[str, str]:
    """Extract owner and repository slug from Repository record."""
    if repo.owner and repo.name:
        return repo.owner, repo.name
    try:
        info = parse_repo_info(repo.url)
        return info["owner"], info["name"]
    except Exception as exc:
        raise ChangeRadarException(f"Cannot derive GitHub owner/repo from URL '{repo.url}': {exc}") from exc


def get_pull_request(repo_id: str, pr_number: int, db: Session) -> Optional[PullRequest]:
    """Retrieve a single pull request with strict repository isolation."""
    return (
        db.query(PullRequest)
        .filter(
            PullRequest.repository_id == repo_id,
            PullRequest.pr_number == pr_number,
        )
        .first()
    )


def list_repository_pull_requests(
    repo_id: str,
    db: Session,
    state: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> List[PullRequest]:
    """List pull requests for a repository with optional state filter and pagination."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise RepositoryNotFoundError(repo_id)

    query = db.query(PullRequest).filter(PullRequest.repository_id == repo_id)
    if state and isinstance(state, str) and state.lower() != "all":
        query = query.filter(PullRequest.state == state.lower())

    resolved_limit = limit if isinstance(limit, int) else 50
    resolved_offset = offset if isinstance(offset, int) else 0

    return (
        query.order_by(PullRequest.pr_number.desc())
        .offset(resolved_offset)
        .limit(min(resolved_limit, 100))
        .all()
    )


def upsert_pull_request_record(
    repo_id: str,
    pr_data: Dict[str, Any],
    db: Session,
) -> Tuple[PullRequest, bool]:
    """Insert or update a PullRequest database record with head SHA change detection.

    Returns:
        tuple[PullRequest, bool]: (pull_request_record, head_sha_changed)
    """
    pr_number = pr_data["pr_number"]
    new_head_sha = pr_data.get("head_sha") or ""
    new_base_sha = pr_data.get("base_sha") or ""
    new_title = pr_data.get("title") or f"PR #{pr_number}"
    resolved_state = pr_data.get("state", "open")
    now = datetime.utcnow()

    existing = (
        db.query(PullRequest)
        .filter(
            PullRequest.repository_id == repo_id,
            PullRequest.pr_number == pr_number,
        )
        .first()
    )

    head_sha_changed = False

    if existing:
        if existing.head_sha != new_head_sha:
            head_sha_changed = True
            logger.info(
                "PR #%d on repo %s updated head SHA: %s -> %s",
                pr_number,
                repo_id,
                existing.head_sha[:8],
                new_head_sha[:8],
            )

        existing.title = new_title
        existing.description = pr_data.get("description")
        existing.author = pr_data.get("author") or existing.author
        existing.state = resolved_state
        existing.base_branch = pr_data.get("base_branch") or existing.base_branch
        existing.base_sha = new_base_sha or existing.base_sha
        existing.head_branch = pr_data.get("head_branch") or existing.head_branch
        existing.head_sha = new_head_sha or existing.head_sha
        existing.html_url = pr_data.get("html_url") or existing.html_url
        existing.draft = bool(pr_data.get("draft", False))
        existing.mergeable = pr_data.get("mergeable")
        if pr_data.get("merged_at"):
            existing.merged_at = pr_data["merged_at"]
        existing.last_synced_at = now
        existing.updated_at = pr_data.get("updated_at") or now

        db.commit()
        db.refresh(existing)
        return existing, head_sha_changed

    # Create new record
    created_at = pr_data.get("created_at") or now
    updated_at = pr_data.get("updated_at") or now

    pr_record = PullRequest(
        repository_id=repo_id,
        github_pr_id=pr_data.get("github_pr_id"),
        pr_number=pr_number,
        title=new_title,
        description=pr_data.get("description"),
        author=pr_data.get("author"),
        state=resolved_state,
        base_branch=pr_data.get("base_branch") or "main",
        base_sha=new_base_sha,
        head_branch=pr_data.get("head_branch") or "feature",
        head_sha=new_head_sha,
        html_url=pr_data.get("html_url"),
        draft=bool(pr_data.get("draft", False)),
        mergeable=pr_data.get("mergeable"),
        merged_at=pr_data.get("merged_at"),
        created_at=created_at,
        updated_at=updated_at,
        last_synced_at=now,
    )
    db.add(pr_record)
    db.commit()
    db.refresh(pr_record)
    return pr_record, False


def sync_single_pull_request(
    repo_id: str,
    pr_number: int,
    db: Session,
    client: Optional[GitHubClient] = None,
) -> Tuple[PullRequest, bool]:
    """Synchronize a single pull request from GitHub into the database.

    Returns:
        tuple[PullRequest, bool]: (synced_pr, head_sha_changed)
    """
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise RepositoryNotFoundError(repo_id)

    owner, repo_name = _resolve_repo_coordinates(repo)
    gh_client = client or get_github_client()

    raw_pr = gh_client.get_pull_request(owner, repo_name, pr_number)

    # Resolve state: GitHub marks merged PRs as state='closed' with merged_at populated
    raw_state = raw_pr.get("state", "open").lower()
    merged_at = _parse_github_datetime(raw_pr.get("merged_at"))
    if raw_pr.get("merged") or merged_at:
        resolved_state = "merged"
    else:
        resolved_state = raw_state

    pr_data = {
        "pr_number": pr_number,
        "github_pr_id": raw_pr.get("id"),
        "title": raw_pr.get("title") or f"PR #{pr_number}",
        "description": raw_pr.get("body"),
        "author": raw_pr.get("author"),
        "state": resolved_state,
        "base_branch": raw_pr.get("base_ref") or "main",
        "base_sha": raw_pr.get("base_sha") or "",
        "head_branch": raw_pr.get("head_ref") or "feature",
        "head_sha": raw_pr.get("head_sha") or "",
        "html_url": raw_pr.get("html_url"),
        "draft": bool(raw_pr.get("draft", False)),
        "mergeable": raw_pr.get("mergeable"),
        "merged_at": merged_at,
        "created_at": _parse_github_datetime(raw_pr.get("created_at")),
        "updated_at": _parse_github_datetime(raw_pr.get("updated_at")),
    }

    return upsert_pull_request_record(repo_id, pr_data, db)


def sync_repository_pull_requests(
    repo_id: str,
    db: Session,
    state: str = "open",
    client: Optional[GitHubClient] = None,
    per_page: int = 30,
) -> Dict[str, Any]:
    """Synchronize a batch of pull requests for a repository from GitHub.

    Returns:
        dict: Sync summary with counts of total, created, updated, and head_sha_updated.
    """
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise RepositoryNotFoundError(repo_id)

    owner, repo_name = _resolve_repo_coordinates(repo)
    gh_client = client or get_github_client()

    raw_prs = gh_client.list_pull_requests(owner, repo_name, state=state, per_page=per_page)

    created_count = 0
    updated_count = 0
    head_changed_count = 0
    synced_prs: List[PullRequest] = []

    for raw in raw_prs:
        pr_num = raw.get("number")
        if not pr_num or not isinstance(pr_num, int):
            continue

        try:
            # Sync full PR details to capture complete base/head SHAs and merge status
            pr_obj, head_changed = sync_single_pull_request(
                repo_id=repo_id,
                pr_number=pr_num,
                db=db,
                client=gh_client,
            )
            synced_prs.append(pr_obj)
            if head_changed:
                head_changed_count += 1
                updated_count += 1
            else:
                updated_count += 1
        except Exception as exc:
            logger.warning("Failed to sync PR #%s on %s/%s: %s", pr_num, owner, repo_name, exc)

    return {
        "repository_id": repo_id,
        "synced_count": len(synced_prs),
        "head_changed_count": head_changed_count,
        "pull_requests": synced_prs,
    }
