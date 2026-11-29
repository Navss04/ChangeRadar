"""API Endpoints for Pull Request Management and Synchronization (Phase 19.2)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.exceptions import (
    ChangeRadarException,
    GitHubAPIError,
    GitHubResourceNotFoundError,
    RepositoryNotFoundError,
)
from app.database import get_db
from app.models.repository import Repository
from app.schemas.pull_request import (
    PullRequestAnalysisResponse,
    PullRequestPublishResponse,
    PullRequestResponse,
    PullRequestSyncResponse,
)
from app.services import pr_analysis_service, pr_publishing_service, pull_request_service

router = APIRouter()


@router.get(
    "/repositories/{repo_id}/pull-requests",
    response_model=List[PullRequestResponse],
    summary="List pull requests for a repository",
)
def list_pull_requests(
    repo_id: str,
    state: Optional[str] = Query(None, description="Filter by state ('open', 'closed', 'merged', 'all')"),
    limit: int = Query(50, ge=1, le=100, description="Page limit"),
    offset: int = Query(0, ge=0, description="Page offset"),
    db: Session = Depends(get_db),
):
    """Retrieve indexed pull requests for a given repository with repository isolation."""
    resolved_state = state if isinstance(state, str) else None
    resolved_limit = limit if isinstance(limit, int) else 50
    resolved_offset = offset if isinstance(offset, int) else 0

    try:
        return pull_request_service.list_repository_pull_requests(
            repo_id=repo_id,
            db=db,
            state=resolved_state,
            limit=resolved_limit,
            offset=resolved_offset,
        )
    except RepositoryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found.",
        )


@router.post(
    "/repositories/{repo_id}/pull-requests/sync",
    response_model=PullRequestSyncResponse,
    summary="Synchronize pull requests from GitHub",
)
def sync_pull_requests(
    repo_id: str,
    state: str = Query("open", description="GitHub PR state to sync ('open', 'closed', 'all')"),
    per_page: int = Query(30, ge=1, le=100, description="Maximum PRs to fetch from GitHub"),
    db: Session = Depends(get_db),
):
    """Fetch latest pull requests from GitHub and update the database."""
    try:
        result = pull_request_service.sync_repository_pull_requests(
            repo_id=repo_id,
            db=db,
            state=state,
            per_page=per_page,
        )
        return result
    except RepositoryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found.",
        )
    except GitHubAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"GitHub API error during sync: {exc.message}",
        )
    except ChangeRadarException as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )


@router.get(
    "/repositories/{repo_id}/pull-requests/{pr_number}",
    response_model=PullRequestResponse,
    summary="Get single pull request details",
)
def get_pull_request(
    repo_id: str,
    pr_number: int,
    refresh: bool = Query(False, description="Whether to refresh metadata directly from GitHub"),
    db: Session = Depends(get_db),
):
    """Retrieve details of a specific pull request by number."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found.",
        )

    if refresh:
        try:
            pr, _ = pull_request_service.sync_single_pull_request(
                repo_id=repo_id,
                pr_number=pr_number,
                db=db,
            )
            return pr
        except GitHubResourceNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Pull request #{pr_number} not found on GitHub.",
            )
        except GitHubAPIError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"GitHub API error: {exc.message}",
            )

    pr = pull_request_service.get_pull_request(repo_id=repo_id, pr_number=pr_number, db=db)
    if not pr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pull request #{pr_number} not found for repository '{repo_id}'.",
        )
    return pr


@router.get(
    "/repositories/{repo_id}/pull-requests/{pr_number}/analysis",
    response_model=PullRequestAnalysisResponse,
    summary="Get latest PR impact analysis and policy evaluation",
)
def get_pr_analysis_endpoint(
    repo_id: str,
    pr_number: int,
    head_sha: Optional[str] = Query(None, description="Optional head commit SHA to filter"),
    db: Session = Depends(get_db),
):
    """Retrieve the latest stored change impact analysis and RiskPolicy evaluation for a PR."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found.",
        )

    pr = pull_request_service.get_pull_request(repo_id=repo_id, pr_number=pr_number, db=db)
    if not pr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pull request #{pr_number} not found for repository '{repo_id}'.",
        )

    resolved_head_sha = head_sha if isinstance(head_sha, str) else None

    analysis = pr_analysis_service.get_pr_analysis(
        repo_id=repo_id,
        pr_number=pr_number,
        db=db,
        head_sha=resolved_head_sha,
    )
    if not analysis:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No analysis found for pull request #{pr_number} on repository '{repo_id}'.",
        )
    return analysis


@router.post(
    "/repositories/{repo_id}/pull-requests/{pr_number}/analyze",
    response_model=PullRequestAnalysisResponse,
    summary="Trigger deterministic PR change-impact analysis and policy evaluation",
)
def analyze_pr_endpoint(
    repo_id: str,
    pr_number: int,
    force: bool = Query(True, description="Whether to re-run analysis if already completed for head SHA"),
    db: Session = Depends(get_db),
):
    """Trigger a deterministic change impact analysis and RiskPolicy evaluation for a PR."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found.",
        )

    pr = pull_request_service.get_pull_request(repo_id=repo_id, pr_number=pr_number, db=db)
    if not pr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pull request #{pr_number} not found for repository '{repo_id}'.",
        )

    resolved_force = force if isinstance(force, bool) else True

    try:
        analysis = pr_analysis_service.run_pr_analysis(
            repo_id=repo_id,
            pr_number=pr_number,
            db=db,
            force=resolved_force,
        )
        return analysis
    except ChangeRadarException as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error executing PR analysis: {exc}",
        )


@router.post(
    "/repositories/{repo_id}/pull-requests/{pr_number}/publish",
    response_model=PullRequestPublishResponse,
    summary="Publish PR analysis results to GitHub (PR comment and commit status)",
)
def publish_pr_analysis_endpoint(
    repo_id: str,
    pr_number: int,
    analysis_id: Optional[str] = Query(None, description="Optional specific analysis ID to publish"),
    db: Session = Depends(get_db),
):
    """Publish the latest (or specific) deterministic PR analysis results directly to GitHub.

    Posts a Markdown analysis summary comment (updating in-place if one already exists)
    and registers a commit status check on the analyzed commit SHA.
    """
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found.",
        )

    pr = pull_request_service.get_pull_request(repo_id=repo_id, pr_number=pr_number, db=db)
    if not pr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pull request #{pr_number} not found for repository '{repo_id}'.",
        )

    resolved_analysis_id = analysis_id if isinstance(analysis_id, str) else None

    try:
        result = pr_publishing_service.publish_pr_analysis(
            repo_id=repo_id,
            pr_number=pr_number,
            db=db,
            analysis_id=resolved_analysis_id,
        )
        return PullRequestPublishResponse(**result)
    except RepositoryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found.",
        )
    except GitHubAuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"GitHub authentication failed: {exc.message}",
        )
    except GitHubPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"GitHub permission denied: {exc.message}",
        )
    except GitHubRateLimitExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"GitHub API rate limit exceeded: {exc.message}",
        )
    except ChangeRadarException as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error publishing PR analysis: {exc}",
        )
