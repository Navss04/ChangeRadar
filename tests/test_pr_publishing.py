"""Comprehensive tests for ChangeRadar Phase 19.5: Publish Analysis Results to GitHub Pull Requests.

Covers all 14 required verification scenarios:
1. Creating a new PR comment.
2. Updating an existing ChangeRadar comment (marker: <!-- ChangeRadar Analysis -->).
3. Preventing duplicate comments (in-place upsertion).
4. Publishing PASSED status check ('success').
5. Publishing WARNING status check ('neutral').
6. Publishing FAILED status check ('failure').
7. Publishing analysis-error status check ('error').
8. Publishing against the exact analyzed head SHA.
9. Rejecting stale analysis (PR head SHA updated after analysis).
10. Missing GitHub credentials.
11. Insufficient permissions (403) and rate limiting (429).
12. Partial publishing failures (comment succeeds, status check fails).
13. Repository isolation (cross-tenant access prevented).
14. API endpoint behavior (POST /api/v1/repositories/{repo_id}/pull-requests/{pr_number}/publish).
"""

from datetime import datetime
import json
import uuid
from typing import Any, Dict, List

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints.pull_requests import publish_pr_analysis_endpoint
from app.core.exceptions import (
    ChangeRadarException,
    GitHubAuthenticationError,
    GitHubPermissionError,
    GitHubRateLimitExceededError,
)
from app.database import Base
from app.models.pull_request import PullRequest
from app.models.pull_request_analysis import PullRequestAnalysis
from app.models.repository import Repository
from app.services import pr_publishing_service
from app.services.github_auth import AnonymousAuthProvider, TokenAuthProvider
from app.services.github_client import GitHubClient
from app.services.pr_publishing_service import (
    CHANGERADAR_COMMENT_MARKER,
    COMMIT_STATUS_CONTEXT,
    format_pr_analysis_comment,
    map_policy_verdict_to_status,
)


@pytest.fixture
def db_session():
    """In-memory SQLite database session fixture."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def sample_repo(db_session):
    """Fixture providing a registered Repository in the database."""
    repo = Repository(
        id=str(uuid.uuid4()),
        name="changeradar",
        owner="octocat",
        url="https://github.com/octocat/changeradar",
        branch="main",
        status="indexed",
    )
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


@pytest.fixture
def second_repo(db_session):
    """Fixture providing an isolated second repository."""
    repo = Repository(
        id=str(uuid.uuid4()),
        name="otherproject",
        owner="otherorg",
        url="https://github.com/otherorg/otherproject",
        branch="main",
        status="indexed",
    )
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


@pytest.fixture
def sample_pr(db_session, sample_repo):
    """Fixture providing a PullRequest record."""
    pr = PullRequest(
        id=str(uuid.uuid4()),
        repository_id=sample_repo.id,
        pr_number=42,
        title="Add payment gateway refactor",
        author="alice",
        state="open",
        base_branch="main",
        base_sha="base_1111222233334444555566667777888899990000",
        head_branch="feature/payment",
        head_sha="head_aaaabbbbccccddddeeeeffff0000111122223333",
    )
    db_session.add(pr)
    db_session.commit()
    db_session.refresh(pr)
    return pr


@pytest.fixture
def sample_analysis(db_session, sample_repo, sample_pr):
    """Fixture providing a completed PullRequestAnalysis record."""
    now = datetime.utcnow()
    analysis = PullRequestAnalysis(
        id=str(uuid.uuid4()),
        repository_id=sample_repo.id,
        pull_request_id=sample_pr.id,
        pr_number=sample_pr.pr_number,
        base_sha=sample_pr.base_sha,
        head_sha=sample_pr.head_sha,
        status="completed",
        overall_risk="low",
        risk_score=12.5,
        policy_status="PASSED",
        policy_evaluation={
            "status": "PASSED",
            "summary": "Policy Gate PASSED: All checks satisfied",
            "rules_triggered": [],
        },
        impact_summary={
            "changed_files_count": 2,
            "changed_files": ["calculator.py", "tests/test_calculator.py"],
            "modified_symbols_count": 1,
            "directly_affected_count": 0,
            "indirectly_affected_count": 0,
            "total_blast_radius": 0,
            "max_dependency_depth": 0,
            "breaking_changes_count": 0,
            "breaking_changes": [],
            "recommended_tests_count": 1,
        },
        details={
            "suggested_verifications": ["Execute test 'test_add' in tests/test_calculator.py."],
        },
        created_at=now,
        completed_at=now,
    )
    db_session.add(analysis)
    db_session.commit()
    db_session.refresh(analysis)
    return analysis


# ---------------------------------------------------------------------------
# 1. Creating a New PR Comment
# ---------------------------------------------------------------------------


def test_create_new_pr_comment(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify posting a fresh PR comment when no existing ChangeRadar comment is found."""
    posted_comments: List[Dict[str, Any]] = []

    def mock_transport(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if request.method == "GET" and url_path == "/repos/octocat/changeradar/issues/42/comments":
            # No existing comments
            return httpx.Response(200, json=[])
        elif request.method == "POST" and url_path == "/repos/octocat/changeradar/issues/42/comments":
            data = json.loads(request.content)
            comment_record = {
                "id": 901,
                "body": data["body"],
                "user": {"login": "changeradar-bot[bot]"},
                "html_url": "https://github.com/octocat/changeradar/issues/42#issuecomment-901",
            }
            posted_comments.append(comment_record)
            return httpx.Response(201, json=comment_record)
        elif request.method == "POST" and f"/repos/octocat/changeradar/statuses/{sample_pr.head_sha}" in url_path:
            return httpx.Response(201, json={"id": 801, "state": "success", "context": COMMIT_STATUS_CONTEXT})
        return httpx.Response(404)

    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_test_token_valid"),
        transport=httpx.MockTransport(mock_transport),
    )

    result = pr_publishing_service.publish_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=sample_pr.pr_number,
        db=db_session,
        client=client,
    )

    assert result["overall_status"] == "published"
    assert result["comment_published"] is True
    assert result["comment_action"] == "created"
    assert result["comment_id"] == 901
    assert len(posted_comments) == 1
    assert CHANGERADAR_COMMENT_MARKER in posted_comments[0]["body"]
    assert "Policy Gate Verdict" in posted_comments[0]["body"]


# ---------------------------------------------------------------------------
# 2. Updating an Existing ChangeRadar Comment & 3. Duplicate Prevention
# ---------------------------------------------------------------------------


def test_update_existing_pr_comment_and_prevent_duplicates(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify that an existing ChangeRadar comment is updated in-place without creating duplicates."""
    comments_db = [
        {
            "id": 555,
            "body": f"{CHANGERADAR_COMMENT_MARKER}\n## Old ChangeRadar Summary\nOld score: 40.0",
            "user": {"login": "changeradar-bot[bot]"},
            "html_url": "https://github.com/octocat/changeradar/issues/42#issuecomment-555",
        },
        {
            "id": 556,
            "body": "A regular human comment on the PR",
            "user": {"login": "human-reviewer"},
            "html_url": "https://github.com/octocat/changeradar/issues/42#issuecomment-556",
        },
    ]

    updated_calls: List[Dict[str, Any]] = []
    created_calls: List[Dict[str, Any]] = []

    def mock_transport(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if request.method == "GET" and url_path == "/repos/octocat/changeradar/issues/42/comments":
            return httpx.Response(200, json=comments_db)
        elif request.method == "PATCH" and url_path == "/repos/octocat/changeradar/issues/comments/555":
            data = json.loads(request.content)
            updated_calls.append(data)
            return httpx.Response(200, json={"id": 555, "body": data["body"], "html_url": "..."})
        elif request.method == "POST" and url_path == "/repos/octocat/changeradar/issues/42/comments":
            data = json.loads(request.content)
            created_calls.append(data)
            return httpx.Response(201, json={"id": 999, "body": data["body"]})
        elif request.method == "POST" and f"/repos/octocat/changeradar/statuses/{sample_pr.head_sha}" in url_path:
            return httpx.Response(201, json={"id": 802, "state": "success"})
        return httpx.Response(404)

    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_test_token_valid"),
        transport=httpx.MockTransport(mock_transport),
    )

    result = pr_publishing_service.publish_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=sample_pr.pr_number,
        db=db_session,
        client=client,
    )

    assert result["comment_published"] is True
    assert result["comment_action"] == "updated"
    assert result["comment_id"] == 555
    # Ensure PATCH was invoked and POST was NOT called (no duplicate comments)
    assert len(updated_calls) == 1
    assert len(created_calls) == 0
    assert CHANGERADAR_COMMENT_MARKER in updated_calls[0]["body"]


# ---------------------------------------------------------------------------
# 4, 5, 6, 7. Publishing PASSED, WARNING, FAILED, and Error Status Checks
# ---------------------------------------------------------------------------


def test_publish_passed_status(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify PASSED verdict maps to 'success' status check."""
    sample_analysis.policy_status = "PASSED"
    db_session.commit()

    captured_statuses: List[Dict[str, Any]] = []

    def mock_transport(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if "issues/42/comments" in url_path:
            return httpx.Response(200, json=[]) if request.method == "GET" else httpx.Response(201, json={"id": 1})
        elif "statuses" in url_path:
            data = json.loads(request.content)
            captured_statuses.append(data)
            return httpx.Response(201, json={"id": 101, "state": data["state"]})
        return httpx.Response(404)

    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_test_token_valid"),
        transport=httpx.MockTransport(mock_transport),
    )

    result = pr_publishing_service.publish_pr_analysis(sample_repo.id, sample_pr.pr_number, db_session, client=client)
    assert result["status_published"] is True
    assert result["status_state"] == "success"
    assert len(captured_statuses) == 1
    assert captured_statuses[0]["state"] == "success"
    assert captured_statuses[0]["context"] == COMMIT_STATUS_CONTEXT


def test_publish_warning_status(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify WARNING verdict maps to 'success' status with warning/review description while preserving WARNING in DB and comment."""
    sample_analysis.policy_status = "WARNING"
    sample_analysis.risk_score = 38.0
    db_session.commit()

    captured_statuses: List[Dict[str, Any]] = []

    def mock_transport(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if "issues/42/comments" in url_path:
            return httpx.Response(200, json=[]) if request.method == "GET" else httpx.Response(201, json={"id": 1})
        elif "statuses" in url_path:
            data = json.loads(request.content)
            captured_statuses.append(data)
            return httpx.Response(201, json={"id": 102, "state": data["state"]})
        return httpx.Response(404)

    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_test_token_valid"),
        transport=httpx.MockTransport(mock_transport),
    )

    result = pr_publishing_service.publish_pr_analysis(sample_repo.id, sample_pr.pr_number, db_session, client=client)
    assert result["status_published"] is True
    # GitHub status state must be valid ('success', NOT 'neutral')
    assert result["status_state"] == "success"
    assert result["status_state"] in {"error", "failure", "pending", "success"}
    assert len(captured_statuses) == 1
    assert captured_statuses[0]["state"] == "success"
    # Description clearly informs reviewer of warnings
    assert "WARNINGS detected" in captured_statuses[0]["description"]
    assert "review recommended" in captured_statuses[0]["description"]

    # Database and PR comment retain detailed WARNING verdict
    db_analysis = db_session.query(PullRequestAnalysis).filter(PullRequestAnalysis.id == sample_analysis.id).first()
    assert db_analysis.policy_status == "WARNING"
    formatted_comment = format_pr_analysis_comment(sample_analysis, sample_repo, sample_pr)
    assert "⚠️ **WARNING**" in formatted_comment


def test_publish_failed_status(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify FAILED verdict maps to 'failure' status check."""
    sample_analysis.policy_status = "FAILED"
    db_session.commit()

    captured_statuses: List[Dict[str, Any]] = []

    def mock_transport(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if "issues/42/comments" in url_path:
            return httpx.Response(200, json=[]) if request.method == "GET" else httpx.Response(201, json={"id": 1})
        elif "statuses" in url_path:
            data = json.loads(request.content)
            captured_statuses.append(data)
            return httpx.Response(201, json={"id": 103, "state": data["state"]})
        return httpx.Response(404)

    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_test_token_valid"),
        transport=httpx.MockTransport(mock_transport),
    )

    result = pr_publishing_service.publish_pr_analysis(sample_repo.id, sample_pr.pr_number, db_session, client=client)
    assert result["status_published"] is True
    assert result["status_state"] == "failure"
    assert len(captured_statuses) == 1
    assert captured_statuses[0]["state"] == "failure"


def test_publish_analysis_error_status(sample_analysis):
    """Verify incomplete or failed analysis maps to 'error' status."""
    sample_analysis.status = "failed"
    state, desc = map_policy_verdict_to_status(sample_analysis)
    assert state == "error"
    assert "failed" in desc


# ---------------------------------------------------------------------------
# 8. Publishing Against Exact Analyzed Head SHA
# ---------------------------------------------------------------------------


def test_publish_against_exact_head_sha(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify commit status check is posted strictly to the analyzed head SHA endpoint."""
    targeted_shas: List[str] = []

    def mock_transport(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if "issues/42/comments" in url_path:
            return httpx.Response(200, json=[]) if request.method == "GET" else httpx.Response(201, json={"id": 1})
        elif "/statuses/" in url_path:
            sha = url_path.split("/statuses/")[-1]
            targeted_shas.append(sha)
            return httpx.Response(201, json={"id": 104, "state": "success"})
        return httpx.Response(404)

    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_test_token_valid"),
        transport=httpx.MockTransport(mock_transport),
    )

    pr_publishing_service.publish_pr_analysis(sample_repo.id, sample_pr.pr_number, db_session, client=client)
    assert len(targeted_shas) == 1
    assert targeted_shas[0] == sample_analysis.head_sha


# ---------------------------------------------------------------------------
# 9. Rejecting Stale Analysis
# ---------------------------------------------------------------------------


def test_reject_stale_analysis(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify attempting to publish an analysis for an outdated head SHA is rejected."""
    # Author pushes new commit (PR head_sha changes)
    sample_pr.head_sha = "head_new_commit_different_from_analysis_sha"
    db_session.commit()

    with pytest.raises(ChangeRadarException, match="Cannot publish stale analysis"):
        pr_publishing_service.publish_pr_analysis(
            repo_id=sample_repo.id,
            pr_number=sample_pr.pr_number,
            db=db_session,
        )


# ---------------------------------------------------------------------------
# 10. Missing GitHub Credentials
# ---------------------------------------------------------------------------


def test_missing_github_credentials(sample_repo, sample_pr, sample_analysis, db_session):
    """Verify attempting to publish with empty/missing credentials raises authentication error."""
    # 1. Direct empty token constructor raises ValueError
    with pytest.raises(ValueError, match="non-empty string"):
        TokenAuthProvider("")

    # 2. Anonymous provider without token trying to publish to GitHub 401
    def mock_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Requires authentication"})

    anon_client = GitHubClient(
        auth_provider=AnonymousAuthProvider(),
        transport=httpx.MockTransport(mock_401),
    )
    result = pr_publishing_service.publish_pr_analysis(
        sample_repo.id, sample_pr.pr_number, db_session, client=anon_client
    )
    assert result["overall_status"] == "failed"
    assert any("401" in err or "authentication" in err.lower() for err in result["errors"])



# ---------------------------------------------------------------------------
# 11. Insufficient Permissions (403) and Rate Limiting (429)
# ---------------------------------------------------------------------------


def test_insufficient_permissions_and_rate_limiting(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify HTTP 403 (insufficient permissions) and 429 (rate limit) are cleanly caught and handled."""
    # Test 403: Insufficient permission
    def mock_403(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"message": "Resource not accessible by integration"})

    client_403 = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_token"),
        transport=httpx.MockTransport(mock_403),
    )
    result_403 = pr_publishing_service.publish_pr_analysis(
        sample_repo.id, sample_pr.pr_number, db_session, client=client_403
    )
    assert result_403["overall_status"] == "failed"
    assert len(result_403["errors"]) >= 1
    assert any("403" in err or "permission" in err.lower() for err in result_403["errors"])

    # Test 429: Rate limit exceeded
    def mock_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "60"}, json={"message": "API rate limit exceeded"})

    client_429 = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_token"),
        transport=httpx.MockTransport(mock_429),
    )
    result_429 = pr_publishing_service.publish_pr_analysis(
        sample_repo.id, sample_pr.pr_number, db_session, client=client_429
    )
    assert result_429["overall_status"] == "failed"
    assert any("rate limit" in err.lower() for err in result_429["errors"])


# ---------------------------------------------------------------------------
# 12. Partial Publishing Failures
# ---------------------------------------------------------------------------


def test_partial_publishing_failures(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify partial failure (comment succeeds, status check fails) results in 'partially_published' status."""
    def mock_partial(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if "issues/42/comments" in url_path:
            return httpx.Response(200, json=[]) if request.method == "GET" else httpx.Response(201, json={"id": 777})
        elif "/statuses/" in url_path:
            # Status check fails with 403
            return httpx.Response(403, json={"message": "No permission for statuses API"})
        return httpx.Response(404)

    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_token"),
        transport=httpx.MockTransport(mock_partial),
    )

    result = pr_publishing_service.publish_pr_analysis(sample_repo.id, sample_pr.pr_number, db_session, client=client)
    assert result["overall_status"] == "partially_published"
    assert result["comment_published"] is True
    assert result["status_published"] is False
    assert len(result["errors"]) == 1


# ---------------------------------------------------------------------------
# 13. Repository Isolation
# ---------------------------------------------------------------------------


def test_publishing_repository_isolation(db_session, sample_repo, second_repo, sample_pr, sample_analysis):
    """Verify attempting to publish a PR analysis using an unrelated repository ID is rejected."""
    with pytest.raises(ChangeRadarException, match="not found for repository"):
        pr_publishing_service.publish_pr_analysis(
            repo_id=second_repo.id,
            pr_number=sample_pr.pr_number,
            db=db_session,
        )


# ---------------------------------------------------------------------------
# 14. API Endpoint Behavior
# ---------------------------------------------------------------------------


def test_api_publish_endpoint_behavior(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify POST /repositories/{repo_id}/pull-requests/{pr_number}/publish endpoint."""
    def mock_transport(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if "issues/42/comments" in url_path:
            return httpx.Response(200, json=[]) if request.method == "GET" else httpx.Response(201, json={"id": 888, "html_url": "https://github.com/...#888"})
        elif "/statuses/" in url_path:
            return httpx.Response(201, json={"id": 999, "state": "success"})
        return httpx.Response(404)

    # Monkeypatch get_github_client in pr_publishing_service to use mocked transport
    mock_client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_valid_token"),
        transport=httpx.MockTransport(mock_transport),
    )

    orig_get_client = pr_publishing_service.get_github_client
    pr_publishing_service.get_github_client = lambda *args, **kwargs: mock_client
    try:
        response = publish_pr_analysis_endpoint(
            repo_id=sample_repo.id,
            pr_number=sample_pr.pr_number,
            db=db_session,
        )

        assert response.repository_id == sample_repo.id
        assert response.pr_number == sample_pr.pr_number
        assert response.overall_status == "published"
        assert response.comment_published is True
        assert response.status_published is True
        assert response.comment_id == 888

        # 404 on unknown repo
        with pytest.raises(HTTPException) as exc_repo:
            publish_pr_analysis_endpoint(repo_id="non-existent-id", pr_number=42, db=db_session)
        assert exc_repo.value.status_code == 404

        # 404 on unknown PR
        with pytest.raises(HTTPException) as exc_pr:
            publish_pr_analysis_endpoint(repo_id=sample_repo.id, pr_number=9999, db=db_session)
        assert exc_pr.value.status_code == 404

    finally:
        pr_publishing_service.get_github_client = orig_get_client


def test_commit_status_rejects_unsupported_state():
    """Verify GitHubClient rejects unsupported status states client-side (e.g. 'neutral', 'unknown')."""
    client = GitHubClient(auth_provider=TokenAuthProvider("ghp_dummy"))

    # 'neutral' is invalid for GitHub Statuses API
    with pytest.raises(ValueError, match="Invalid GitHub commit status state 'neutral'"):
        client.create_commit_status("owner", "repo", "sha123", state="neutral")

    with pytest.raises(ValueError, match="Invalid GitHub commit status state"):
        client.create_commit_status("owner", "repo", "sha123", state="invalid_state")


def test_github_api_validation_error_422_handling(db_session, sample_repo, sample_pr, sample_analysis):
    """Verify that GitHub HTTP 422 Unprocessable Entity is caught gracefully as a partial publishing failure."""
    def mock_422_transport(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if "issues/42/comments" in url_path:
            return httpx.Response(200, json=[]) if request.method == "GET" else httpx.Response(201, json={"id": 111})
        elif "/statuses/" in url_path:
            return httpx.Response(
                422,
                json={
                    "message": "Validation Failed",
                    "errors": [{"resource": "Status", "code": "custom", "message": "State is invalid"}],
                },
            )
        return httpx.Response(404)

    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_valid_token"),
        transport=httpx.MockTransport(mock_422_transport),
    )

    result = pr_publishing_service.publish_pr_analysis(
        sample_repo.id, sample_pr.pr_number, db_session, client=client
    )

    assert result["overall_status"] == "partially_published"
    assert result["comment_published"] is True
    assert result["status_published"] is False
    assert len(result["errors"]) >= 1
    assert any("422" in err or "validation" in err.lower() for err in result["errors"])
