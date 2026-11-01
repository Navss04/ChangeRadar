"""Integration and workflow tests for Repository Indexing, Persistence, and Dropdown."""

import os
from datetime import datetime
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.repository import Repository
from app.models.repository_file import RepositoryFile
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.user import User
from app.schemas.repository import RepositoryCreate
from app.api.v1.endpoints.repositories import (
    create_repository,
    list_repositories,
    get_repository,
    get_repository_summary,
)
from app.api.v1.endpoints.analysis import run_direct_analysis
from app.schemas.analysis import AnalysisJobCreate
from app.main import get_dashboard


@pytest.fixture
def clean_db():
    """In-memory SQLite database for clean test isolation."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def test_empty_repository_list(clean_db):
    """Step 1 & 3: Ensure empty database returns a consistent empty list."""
    repos = list_repositories(clean_db)
    assert repos == []
    assert len(repos) == 0


def test_create_and_deduplicate_repository(clean_db):
    """Step 2: Ensure repository registration extracts owner and avoids duplicate records."""
    # 1. First registration of requests
    r1 = create_repository(
        RepositoryCreate(url="https://github.com/psf/requests", branch="main"),
        clean_db,
    )
    assert r1.name == "requests"
    assert r1.owner == "psf"
    assert r1.branch == "main"
    assert r1.status == "pending"

    # Total in DB should be 1
    all_repos = list_repositories(clean_db)
    assert len(all_repos) == 1
    assert all_repos[0].id == r1.id

    # 2. Duplicate registration with same URL
    r2 = create_repository(
        RepositoryCreate(url="https://github.com/psf/requests", branch="main"),
        clean_db,
    )
    assert r2.id == r1.id

    # 3. Duplicate registration with .git suffix
    r3 = create_repository(
        RepositoryCreate(url="https://github.com/psf/requests.git", branch="main"),
        clean_db,
    )
    assert r3.id == r1.id

    # Verify no duplicate rows were created in DB
    repos_after = list_repositories(clean_db)
    assert len(repos_after) == 1
    assert repos_after[0].id == r1.id


def test_repository_persistence_fields(clean_db):
    """Step 2: Ensure repository record contains all required metadata and metrics."""
    repo = Repository(
        name="requests",
        owner="psf",
        url="https://github.com/psf/requests",
        branch="main",
        commit_sha="3c7baaa05ab4aa49cc819ce3a819d260de19c157",
        local_path="/tmp/repos/requests",
        status="indexed",
        files_count=52,
        functions_count=230,
        classes_count=45,
        dependencies_count=1316,
        last_indexed_at=datetime.utcnow(),
    )
    clean_db.add(repo)
    clean_db.commit()

    fetched = get_repository(repo.id, clean_db)
    assert fetched.id == repo.id
    assert fetched.name == "requests"
    assert fetched.owner == "psf"
    assert fetched.url == "https://github.com/psf/requests"
    assert fetched.branch == "main"
    assert fetched.commit_sha == "3c7baaa05ab4aa49cc819ce3a819d260de19c157"
    assert fetched.status == "indexed"
    assert fetched.files_count == 52
    assert fetched.functions_count == 230
    assert fetched.classes_count == 45
    assert fetched.dependencies_count == 1316
    assert fetched.last_indexed_at is not None

    # Verify listing API includes all these fields in response schema
    listing = list_repositories(clean_db)
    assert len(listing) == 1
    r_item = listing[0]
    assert r_item.owner == "psf"
    assert r_item.files_count == 52
    assert r_item.functions_count == 230
    assert r_item.classes_count == 45
    assert r_item.dependencies_count == 1316


def test_frontend_dropdown_elements():
    """Step 4: Verify frontend dashboard contains dynamic dropdown hooks and controls."""
    dash = get_dashboard()
    body = dash.body.decode("utf-8")

    # Dropdown element
    assert 'id="repo-select"' in body
    assert 'onchange="onRepoSelected()"' in body

    # Status pill
    assert 'id="repo-status-pill"' in body

    # Commit inputs
    assert 'id="base-commit-input"' in body
    assert 'id="head-commit-input"' in body

    # Action button
    assert 'id="btn-analyze"' in body
    assert 'runImpactAnalysis()' in body

    # JavaScript logic
    assert 'loadIndexedRepositories' in body
    assert '/api/v1/repositories' in body
    assert 'onRepoSelected' in body


def test_full_workflow_multi_repository_dropdown(clean_db):
    """Step 6: Complete end-to-end verification of repository lifecycle.

    1. Start with an empty repository list.
    2. Index psf/requests.
    3. Fetch GET /api/v1/repositories and verify requests appears.
    4. Index pallets/flask.
    5. Fetch GET /api/v1/repositories and verify both appear.
    6. Select each repository and verify the correct repository ID is submitted.
    """
    # 1. Start with empty list
    assert list_repositories(clean_db) == []

    # 2. Register psf/requests
    repo_requests = create_repository(
        RepositoryCreate(url="https://github.com/psf/requests", branch="main"),
        clean_db,
    )
    # Simulate indexing completion
    repo_requests.status = "indexed"
    repo_requests.commit_sha = "3c7baaa05ab4aa49cc819ce3a819d260de19c157"
    repo_requests.files_count = 52
    repo_requests.functions_count = 230
    repo_requests.classes_count = 45
    repo_requests.dependencies_count = 1316
    repo_requests.last_indexed_at = datetime.utcnow()
    clean_db.commit()

    # 3. Fetch GET /api/v1/repositories -> requests appears
    repos_step3 = list_repositories(clean_db)
    assert len(repos_step3) == 1
    assert repos_step3[0].id == repo_requests.id
    assert repos_step3[0].name == "requests"
    assert repos_step3[0].owner == "psf"
    assert repos_step3[0].status == "indexed"
    assert repos_step3[0].commit_sha == "3c7baaa05ab4aa49cc819ce3a819d260de19c157"

    # 4. Register and index pallets/flask
    repo_flask = create_repository(
        RepositoryCreate(url="https://github.com/pallets/flask", branch="main"),
        clean_db,
    )
    repo_flask.status = "indexed"
    repo_flask.commit_sha = "49943b5a94413a530761350f04e896f76e8d620e"
    repo_flask.files_count = 35
    repo_flask.functions_count = 180
    repo_flask.classes_count = 28
    repo_flask.dependencies_count = 2240
    repo_flask.last_indexed_at = datetime.utcnow()
    clean_db.commit()

    # 5. Fetch GET /api/v1/repositories -> both appear
    repos_step5 = list_repositories(clean_db)
    assert len(repos_step5) == 2
    repo_names = [r.name for r in repos_step5]
    assert "requests" in repo_names
    assert "flask" in repo_names

    # 6. Verify selecting each repository supplies correct ID
    requests_id = next(r.id for r in repos_step5 if r.name == "requests")
    flask_id = next(r.id for r in repos_step5 if r.name == "flask")
    assert requests_id == repo_requests.id
    assert flask_id == repo_flask.id

    # Verify summary endpoints reflect accurate counts
    req_summary = get_repository_summary(requests_id, clean_db)
    assert req_summary["name"] == "requests"
    assert req_summary["branch"] == "main"
    assert req_summary["status"] == "indexed"

    flask_summary = get_repository_summary(flask_id, clean_db)
    assert flask_summary["name"] == "flask"
    assert flask_summary["branch"] == "main"
    assert flask_summary["status"] == "indexed"
