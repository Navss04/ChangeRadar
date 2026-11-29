"""Comprehensive tests for Phase 19.2: Pull Request Data Model, Service Layer, and Git Integration.

Covers:
- PullRequest model creation, field mappings, and unique constraint enforcement.
- Duplicate PR prevention for the same repository and PR number.
- Cross-repository isolation.
- PR metadata synchronization with mocked GitHubClient (open, closed, and merged states).
- Head SHA update detection.
- Safe PR ref fetching (refs/pull/{pr_number}/head) using temporary local Git repositories.
- Error handling for invalid PR numbers and unavailable references.
- API endpoints (GET /repositories/{id}/pull-requests, POST .../sync, GET .../{pr_number}).
"""

import os
import shutil
import tempfile
import uuid
from datetime import datetime

import git
import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints.pull_requests import (
    get_pull_request as api_get_pull_request,
    list_pull_requests as api_list_pull_requests,
    sync_pull_requests as api_sync_pull_requests,
)
from app.core.exceptions import ChangeRadarException, RepositoryNotFoundError
from app.database import Base
from app.models.pull_request import PullRequest
from app.models.repository import Repository
from app.services import git_service, pull_request_service
from app.services.github_client import GitHubClient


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
        name="test-repo",
        owner="test-org",
        url="https://github.com/test-org/test-repo",
        branch="main",
        status="indexed",
    )
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


@pytest.fixture
def second_repo(db_session):
    """Fixture providing a second Repository to verify multi-tenant repository isolation."""
    repo = Repository(
        id=str(uuid.uuid4()),
        name="other-repo",
        owner="other-org",
        url="https://github.com/other-org/other-repo",
        branch="main",
        status="indexed",
    )
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


@pytest.fixture
def temp_git_pair():
    """Create a temporary upstream Git repository and downstream clone for ref-fetch testing."""
    tmp_dir = tempfile.mkdtemp(prefix="changeradar_test_git_")
    upstream_dir = os.path.join(tmp_dir, "upstream")
    downstream_dir = os.path.join(tmp_dir, "downstream")
    os.makedirs(upstream_dir, exist_ok=True)
    os.makedirs(downstream_dir, exist_ok=True)

    # Initialize upstream repository with initial commit
    upstream_repo = git.Repo.init(upstream_dir)
    upstream_repo.config_writer().set_value("user", "name", "ChangeRadar CI").release()
    upstream_repo.config_writer().set_value("user", "email", "ci@changeradar.local").release()

    init_file = os.path.join(upstream_dir, "README.md")
    with open(init_file, "w", encoding="utf-8") as f:
        f.write("# Upstream Repo\n")
    upstream_repo.index.add(["README.md"])
    base_commit = upstream_repo.index.commit("Initial commit on main")

    # In upstream, create a PR commit and point refs/pull/1/head to it
    feature_file = os.path.join(upstream_dir, "feature.py")
    with open(feature_file, "w", encoding="utf-8") as f:
        f.write("def feature(): return True\n")
    upstream_repo.index.add(["feature.py"])
    pr_head_commit = upstream_repo.index.commit("Add feature in PR #1")
    upstream_repo.git.update_ref("refs/pull/1/head", pr_head_commit.hexsha)

    # Initialize downstream repository and set remote pointing to upstream
    downstream_repo = git.Repo.init(downstream_dir)
    downstream_repo.config_writer().set_value("user", "name", "ChangeRadar CI").release()
    downstream_repo.config_writer().set_value("user", "email", "ci@changeradar.local").release()
    upstream_uri = upstream_dir.replace("\\", "/")
    downstream_repo.create_remote("origin", upstream_uri)

    # Create dummy initial file in downstream so HEAD is valid
    downstream_init = os.path.join(downstream_dir, "README.md")
    with open(downstream_init, "w", encoding="utf-8") as f:
        f.write("# Downstream\n")
    downstream_repo.index.add(["README.md"])
    downstream_repo.index.commit("Init downstream")

    yield {
        "upstream_dir": upstream_dir,
        "downstream_dir": downstream_dir,
        "base_sha": base_commit.hexsha,
        "head_sha": pr_head_commit.hexsha,
    }

    # Cleanup with read-only file handling on Windows
    def onerror(func, path, exc_info):
        try:
            os.chmod(path, 0o777)
            func(path)
        except Exception:
            pass

    shutil.rmtree(tmp_dir, onerror=onerror)


# --- 1. Database Model and Constraint Tests ---


def test_pull_request_model_creation(db_session, sample_repo):
    pr = PullRequest(
        repository_id=sample_repo.id,
        github_pr_id=987654,
        pr_number=10,
        title="feat: add change impact pipeline",
        description="Comprehensive change impact tracking",
        author="octocat",
        state="open",
        base_branch="main",
        base_sha="1111111111111111111111111111111111111111",
        head_branch="feature/impact",
        head_sha="2222222222222222222222222222222222222222",
        html_url="https://github.com/test-org/test-repo/pull/10",
        draft=False,
    )
    db_session.add(pr)
    db_session.commit()
    db_session.refresh(pr)

    assert pr.id is not None
    assert pr.pr_number == 10
    assert pr.title == "feat: add change impact pipeline"
    assert pr.state == "open"
    assert pr.base_sha == "1111111111111111111111111111111111111111"
    assert pr.head_sha == "2222222222222222222222222222222222222222"
    assert pr.created_at is not None
    assert pr.last_synced_at is not None
    assert pr.repository.id == sample_repo.id


def test_duplicate_pr_prevention(db_session, sample_repo):
    pr1 = PullRequest(
        repository_id=sample_repo.id,
        pr_number=5,
        title="First PR #5",
        base_branch="main",
        base_sha="aaa",
        head_branch="patch-1",
        head_sha="bbb",
    )
    db_session.add(pr1)
    db_session.commit()

    # Attempting to insert duplicate PR with the same repository_id and pr_number must fail
    pr2 = PullRequest(
        repository_id=sample_repo.id,
        pr_number=5,
        title="Duplicate PR #5",
        base_branch="main",
        base_sha="aaa",
        head_branch="patch-1-dup",
        head_sha="ccc",
    )
    db_session.add(pr2)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_same_pr_number_different_repos_allowed(db_session, sample_repo, second_repo):
    pr1 = PullRequest(
        repository_id=sample_repo.id,
        pr_number=1,
        title="PR #1 in Repo A",
        base_branch="main",
        base_sha="aaa",
        head_branch="feat-a",
        head_sha="bbb",
    )
    pr2 = PullRequest(
        repository_id=second_repo.id,
        pr_number=1,
        title="PR #1 in Repo B",
        base_branch="main",
        base_sha="xxx",
        head_branch="feat-b",
        head_sha="yyy",
    )
    db_session.add(pr1)
    db_session.add(pr2)
    db_session.commit()

    assert pr1.id != pr2.id
    assert pr1.pr_number == pr2.pr_number == 1
    assert pr1.repository_id == sample_repo.id
    assert pr2.repository_id == second_repo.id


def test_repository_isolation(db_session, sample_repo, second_repo):
    pr_a = PullRequest(
        repository_id=sample_repo.id,
        pr_number=100,
        title="Repo A PR",
        base_branch="main",
        base_sha="aaa",
        head_branch="feat",
        head_sha="bbb",
    )
    pr_b = PullRequest(
        repository_id=second_repo.id,
        pr_number=200,
        title="Repo B PR",
        base_branch="main",
        base_sha="xxx",
        head_branch="feat",
        head_sha="yyy",
    )
    db_session.add_all([pr_a, pr_b])
    db_session.commit()

    # Querying sample_repo should ONLY return pr_a
    list_a = pull_request_service.list_repository_pull_requests(sample_repo.id, db_session)
    assert len(list_a) == 1
    assert list_a[0].pr_number == 100

    # Querying second_repo should ONLY return pr_b
    list_b = pull_request_service.list_repository_pull_requests(second_repo.id, db_session)
    assert len(list_b) == 1
    assert list_b[0].pr_number == 200

    # Cross-repo direct retrieval must return None
    assert pull_request_service.get_pull_request(sample_repo.id, 200, db_session) is None
    assert pull_request_service.get_pull_request(second_repo.id, 100, db_session) is None


# --- 2. Pull Request Service & Synchronization Tests ---


def test_sync_single_pull_request_open(db_session, sample_repo):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/test-org/test-repo/pulls/1"
        return httpx.Response(
            200,
            json={
                "id": 123456,
                "number": 1,
                "title": "feat: ast analyzer optimization",
                "state": "open",
                "body": "Improves parsing speed by 40%",
                "user": {"login": "dev1"},
                "base": {"ref": "main", "sha": "1111111111111111111111111111111111111111"},
                "head": {"ref": "feat/ast", "sha": "2222222222222222222222222222222222222222"},
                "html_url": "https://github.com/test-org/test-repo/pull/1",
                "draft": False,
                "mergeable": True,
                "created_at": "2026-11-17T10:00:00Z",
                "updated_at": "2026-11-17T10:30:00Z",
            },
        )

    client = GitHubClient(transport=httpx.MockTransport(mock_handler))
    pr, head_changed = pull_request_service.sync_single_pull_request(
        repo_id=sample_repo.id,
        pr_number=1,
        db=db_session,
        client=client,
    )

    assert pr.pr_number == 1
    assert pr.title == "feat: ast analyzer optimization"
    assert pr.state == "open"
    assert pr.author == "dev1"
    assert pr.base_sha == "1111111111111111111111111111111111111111"
    assert pr.head_sha == "2222222222222222222222222222222222222222"
    assert head_changed is False


def test_sync_single_pull_request_closed_and_merged(db_session, sample_repo):
    # 1. Closed without merge
    def mock_closed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": 2,
                "number": 2,
                "title": "Abandoned proposal",
                "state": "closed",
                "merged_at": None,
                "merged": False,
                "user": {"login": "dev2"},
                "base": {"ref": "main", "sha": "base1"},
                "head": {"ref": "abandoned", "sha": "head1"},
            },
        )

    client_closed = GitHubClient(transport=httpx.MockTransport(mock_closed))
    pr_closed, _ = pull_request_service.sync_single_pull_request(sample_repo.id, 2, db_session, client=client_closed)
    assert pr_closed.state == "closed"
    assert pr_closed.merged_at is None

    # 2. Closed with merge
    def mock_merged(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": 3,
                "number": 3,
                "title": "Merged PR",
                "state": "closed",
                "merged_at": "2026-11-17T11:00:00Z",
                "merged": True,
                "user": {"login": "dev3"},
                "base": {"ref": "main", "sha": "base1"},
                "head": {"ref": "merged-branch", "sha": "head2"},
            },
        )

    client_merged = GitHubClient(transport=httpx.MockTransport(mock_merged))
    pr_merged, _ = pull_request_service.sync_single_pull_request(sample_repo.id, 3, db_session, client=client_merged)
    assert pr_merged.state == "merged"
    assert pr_merged.merged_at is not None


def test_updated_head_sha_detection(db_session, sample_repo):
    # Step 1: Initial sync with head SHA "head_v1"
    def mock_v1(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": 4,
                "number": 4,
                "title": "WIP Feature",
                "state": "open",
                "user": {"login": "dev4"},
                "base": {"ref": "main", "sha": "base_sha"},
                "head": {"ref": "feature", "sha": "head_v1_sha"},
            },
        )

    client_v1 = GitHubClient(transport=httpx.MockTransport(mock_v1))
    pr, head_changed = pull_request_service.sync_single_pull_request(sample_repo.id, 4, db_session, client=client_v1)
    assert pr.head_sha == "head_v1_sha"
    assert head_changed is False

    # Step 2: Second sync where author pushed a new commit "head_v2"
    def mock_v2(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": 4,
                "number": 4,
                "title": "WIP Feature (updated)",
                "state": "open",
                "user": {"login": "dev4"},
                "base": {"ref": "main", "sha": "base_sha"},
                "head": {"ref": "feature", "sha": "head_v2_sha"},
            },
        )

    client_v2 = GitHubClient(transport=httpx.MockTransport(mock_v2))
    pr_updated, head_changed_v2 = pull_request_service.sync_single_pull_request(sample_repo.id, 4, db_session, client=client_v2)
    assert pr_updated.head_sha == "head_v2_sha"
    assert head_changed_v2 is True


def test_sync_repository_pull_requests_batch(db_session, sample_repo):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/test-org/test-repo/pulls":
            return httpx.Response(
                200,
                json=[
                    {"number": 10, "title": "PR 10", "state": "open", "base": {"ref": "main", "sha": "b1"}, "head": {"ref": "f1", "sha": "h1"}, "user": {"login": "u1"}},
                    {"number": 11, "title": "PR 11", "state": "open", "base": {"ref": "main", "sha": "b2"}, "head": {"ref": "f2", "sha": "h2"}, "user": {"login": "u2"}},
                ],
            )
        elif request.url.path == "/repos/test-org/test-repo/pulls/10":
            return httpx.Response(200, json={"id": 10, "number": 10, "title": "PR 10", "state": "open", "base": {"ref": "main", "sha": "b1"}, "head": {"ref": "f1", "sha": "h1"}, "user": {"login": "u1"}})
        elif request.url.path == "/repos/test-org/test-repo/pulls/11":
            return httpx.Response(200, json={"id": 11, "number": 11, "title": "PR 11", "state": "open", "base": {"ref": "main", "sha": "b2"}, "head": {"ref": "f2", "sha": "h2"}, "user": {"login": "u2"}})
        return httpx.Response(404)

    client = GitHubClient(transport=httpx.MockTransport(mock_handler))
    summary = pull_request_service.sync_repository_pull_requests(sample_repo.id, db_session, client=client)

    assert summary["synced_count"] == 2
    assert len(summary["pull_requests"]) == 2

    # Query database to confirm persistence
    all_prs = pull_request_service.list_repository_pull_requests(sample_repo.id, db_session)
    assert len(all_prs) == 2
    assert {p.pr_number for p in all_prs} == {10, 11}


# --- 3. Git Integration Tests (Safe Ref Fetching) ---


def test_git_fetch_pr_head_local_repo(temp_git_pair):
    downstream_path = temp_git_pair["downstream_dir"]
    head_sha = temp_git_pair["head_sha"]

    fetched_sha = git_service.fetch_pr_head(downstream_path, pr_number=1, remote_name="origin")
    assert fetched_sha == head_sha

    # Verify downstream local ref exists
    repo = git.Repo(downstream_path)
    ref_commit = repo.commit("refs/remotes/origin/pr/1")
    assert ref_commit.hexsha == head_sha


def test_git_fetch_pr_invalid_pr_number():
    with pytest.raises(ValueError, match="positive integer"):
        git_service.fetch_pr_head("some/path", pr_number=0)

    with pytest.raises(ValueError, match="positive integer"):
        git_service.fetch_pr_head("some/path", pr_number=-3)

    with pytest.raises(ValueError, match="positive integer"):
        git_service.fetch_pr_head("some/path", pr_number="one")  # type: ignore


def test_git_fetch_pr_missing_reference(temp_git_pair):
    downstream_path = temp_git_pair["downstream_dir"]
    with pytest.raises(ChangeRadarException, match="not found"):
        git_service.fetch_pr_head(downstream_path, pr_number=9999, remote_name="origin")


def test_git_ensure_pr_commits(temp_git_pair):
    downstream_path = temp_git_pair["downstream_dir"]
    base_sha = temp_git_pair["base_sha"]
    head_sha = temp_git_pair["head_sha"]

    res_base, res_head = git_service.ensure_pr_commits(
        local_path=downstream_path,
        pr_number=1,
        base_sha=base_sha,
        head_sha=head_sha,
        remote_name="origin",
    )
    assert res_base == base_sha
    assert res_head == head_sha


# --- 4. API Endpoint Integration Tests ---


def test_api_list_pull_requests(db_session, sample_repo):
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=25,
        title="API Test PR",
        author="alice",
        state="open",
        base_branch="main",
        base_sha="base_sha",
        head_branch="feature",
        head_sha="head_sha",
    )
    db_session.add(pr)
    db_session.commit()

    results = api_list_pull_requests(repo_id=sample_repo.id, db=db_session)
    assert len(results) == 1
    assert results[0].pr_number == 25
    assert results[0].author == "alice"

    # Querying invalid repo raises 404
    with pytest.raises(HTTPException) as exc:
        api_list_pull_requests(repo_id="non-existent", db=db_session)
    assert exc.value.status_code == 404


def test_api_get_pull_request(db_session, sample_repo):
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=7,
        title="Single PR Details",
        author="bob",
        state="open",
        base_branch="main",
        base_sha="base",
        head_branch="patch",
        head_sha="head",
    )
    db_session.add(pr)
    db_session.commit()

    # Successful retrieval
    res = api_get_pull_request(repo_id=sample_repo.id, pr_number=7, refresh=False, db=db_session)
    assert res.pr_number == 7
    assert res.author == "bob"

    # Non-existent PR raises 404
    with pytest.raises(HTTPException) as exc1:
        api_get_pull_request(repo_id=sample_repo.id, pr_number=999, refresh=False, db=db_session)
    assert exc1.value.status_code == 404

    # Non-existent repository raises 404
    with pytest.raises(HTTPException) as exc2:
        api_get_pull_request(repo_id="invalid-repo", pr_number=7, refresh=False, db=db_session)
    assert exc2.value.status_code == 404


def test_api_sync_pull_requests(sample_repo, db_session, monkeypatch):
    def mock_sync(repo_id, db, state="open", per_page=30):
        return {
            "repository_id": repo_id,
            "synced_count": 1,
            "head_changed_count": 0,
            "pull_requests": [
                PullRequest(
                    id="mock-id",
                    repository_id=repo_id,
                    pr_number=50,
                    title="Synced PR",
                    author="carol",
                    state="open",
                    base_branch="main",
                    base_sha="b_sha",
                    head_branch="h_branch",
                    head_sha="h_sha",
                    created_at=datetime.utcnow(),
                    updated_at=datetime.utcnow(),
                    last_synced_at=datetime.utcnow(),
                )
            ],
        }

    monkeypatch.setattr(pull_request_service, "sync_repository_pull_requests", mock_sync)

    result = api_sync_pull_requests(repo_id=sample_repo.id, state="open", per_page=30, db=db_session)
    assert result["synced_count"] == 1
    assert result["pull_requests"][0].pr_number == 50
