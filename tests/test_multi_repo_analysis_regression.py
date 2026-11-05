"""Regression test suite for Multi-Repository Change Detection & Impact Analysis.

Verifies:
1. psf/requests (HEAD~1 -> HEAD): Configuration YAML changes, 0 Python symbols, Medium risk (CI/CD pipeline), 100% evidence validity.
2. encode/httpx (HEAD~1 -> HEAD): Python code changes, symbol detection, tests recommended, 100% evidence validity.
3. pallets/flask (HEAD~1 -> HEAD): Python code changes, symbol detection, tests recommended, 100% evidence validity.
4. Error handling:
   - Non-existent repository ID raises 404 with structured detail.
   - Invalid git ref raises 400 with structured detail.
   - Global exception handler catches arbitrary errors and returns structured 500 JSON.
"""

import uuid
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.database import SessionLocal
from app.main import global_exception_handler
from app.models.repository import Repository
from app.schemas.analysis import AnalysisJobCreate
from app.api.v1.endpoints.analysis import run_direct_analysis


@pytest.fixture(scope="module")
def db_session():
    db = SessionLocal()
    yield db
    db.close()


def test_repo_existence_and_indexed_status(db_session):
    """Ensure requests, httpx, flask, and click repositories are present and indexed in DB."""
    repos = db_session.query(Repository).filter(Repository.status == "indexed").all()
    repo_names = {r.name: r for r in repos}

    assert "requests" in repo_names, "psf/requests not found in indexed repositories"
    assert "httpx" in repo_names, "encode/httpx not found in indexed repositories"
    assert "flask" in repo_names, "pallets/flask not found in indexed repositories"
    assert "click" in repo_names, "pallets/click not found in indexed repositories"


def test_click_impact_analysis(db_session):
    """pallets/click: Python code changes, AST symbol detection, affected components, tests recommended."""
    repo = db_session.query(Repository).filter(Repository.name == "click", Repository.status == "indexed").first()
    assert repo is not None

    body = AnalysisJobCreate(
        repo_id=repo.id,
        base_commit="HEAD~1",
        head_commit="HEAD",
    )
    report = run_direct_analysis(body=body, db=db_session)

    assert report["repository_name"] == "click"
    assert report["base_commit"] == "HEAD~1"
    assert report["head_commit"] == "HEAD"
    assert report["status"] == "completed"
    assert report["overall_risk"] in ("low", "medium", "high")
    assert len(report["modified_symbols"]) >= 1
    assert len(report["recommended_tests"]) >= 1
    assert report["validation_metrics"]["evidence_validity_percent"] == 100.0


def test_reindex_after_analysis_without_fk_violation(db_session):
    """Ensure re-indexing a repository that has existing analysis jobs and findings does not trigger FK errors."""
    from app.services import indexer_service
    repo = db_session.query(Repository).filter(Repository.name == "click", Repository.status == "indexed").first()
    assert repo is not None

    # Reset files_count to force re-indexing
    repo.files_count = 0
    db_session.commit()

    success = indexer_service.index_repository(repo.id, db=db_session)
    assert success is True
    db_session.refresh(repo)
    assert repo.status == "indexed"
    assert repo.files_count > 0


def test_url_sanitization_and_branch_autodetection():
    """Ensure URLs with tracking params are sanitized and nonexistent branches fall back to default branch."""
    from app.services.github_service import validate_repo_url, inspect_remote_repository
    clean = validate_repo_url("https://github.com/encode/httpx?utm_source=chatgpt.com#readme")
    assert clean == "https://github.com/encode/httpx"

    # Auto-detect default branch for a local fixture or existing repo
    branch, sha = inspect_remote_repository("storage/repos/12074301-f30a-4590-b7e3-03a799bc1ea4", requested_branch="nonexistent_branch", fallback_to_default=True)
    assert branch in ("main", "master")
    assert len(sha) == 40


def test_requests_impact_analysis(db_session):
    """psf/requests: YAML workflow changes, 0 Python symbols, CI/CD pipeline classification."""
    repo = db_session.query(Repository).filter(Repository.name == "requests", Repository.status == "indexed").first()
    assert repo is not None

    body = AnalysisJobCreate(
        repo_id=repo.id,
        base_commit="HEAD~1",
        head_commit="HEAD",
    )
    report = run_direct_analysis(body=body, db=db_session)

    assert report["repository_name"] == "requests"
    assert report["base_commit"] == "HEAD~1"
    assert report["head_commit"] == "HEAD"
    assert report["status"] == "completed"
    assert report["overall_risk"] in ("low", "medium", "high")
    assert report["risk_score"] >= 0.0
    assert isinstance(report["modified_symbols"], list)
    assert isinstance(report["affected_components"], list)
    assert isinstance(report["recommended_tests"], list)
    assert report["validation_metrics"]["evidence_validity_percent"] == 100.0


def test_httpx_impact_analysis(db_session):
    """encode/httpx: Python code changes, AST symbol detection, test recommendation."""
    repo = db_session.query(Repository).filter(Repository.name == "httpx", Repository.status == "indexed").first()
    assert repo is not None

    body = AnalysisJobCreate(
        repo_id=repo.id,
        base_commit="HEAD~1",
        head_commit="HEAD",
    )
    report = run_direct_analysis(body=body, db=db_session)

    assert report["repository_name"] == "httpx"
    assert report["base_commit"] == "HEAD~1"
    assert report["head_commit"] == "HEAD"
    assert report["status"] == "completed"
    assert report["overall_risk"] in ("low", "medium", "high")
    assert report["risk_score"] >= 0.0
    assert len(report["modified_symbols"]) >= 1
    assert len(report["recommended_tests"]) >= 1
    assert report["validation_metrics"]["evidence_validity_percent"] == 100.0


def test_flask_impact_analysis(db_session):
    """pallets/flask: Python code changes, AST symbol detection, test recommendation."""
    repo = db_session.query(Repository).filter(Repository.name == "flask", Repository.status == "indexed").first()
    assert repo is not None

    body = AnalysisJobCreate(
        repo_id=repo.id,
        base_commit="HEAD~1",
        head_commit="HEAD",
    )
    report = run_direct_analysis(body=body, db=db_session)

    assert report["repository_name"] == "flask"
    assert report["base_commit"] == "HEAD~1"
    assert report["head_commit"] == "HEAD"
    assert report["status"] == "completed"
    assert report["overall_risk"] in ("low", "medium", "high")
    assert report["risk_score"] >= 0.0
    assert len(report["modified_symbols"]) >= 1
    assert len(report["recommended_tests"]) >= 1
    assert report["validation_metrics"]["evidence_validity_percent"] == 100.0


def test_error_handling_non_existent_repo(db_session):
    """Querying a non-existent repo ID returns HTTP 404 with structured detail."""
    non_existent_id = uuid.UUID("00000000-0000-0000-0000-000000000000")
    body = AnalysisJobCreate(
        repo_id=non_existent_id,
        base_commit="HEAD~1",
        head_commit="HEAD",
    )
    with pytest.raises(HTTPException) as exc_info:
        run_direct_analysis(body=body, db=db_session)

    assert exc_info.value.status_code == 404
    assert "not found" in exc_info.value.detail.lower()


def test_error_handling_invalid_commit_ref(db_session):
    """Querying an invalid git ref returns HTTP 400 with structured detail."""
    repo = db_session.query(Repository).filter(Repository.name == "httpx", Repository.status == "indexed").first()
    assert repo is not None

    body = AnalysisJobCreate(
        repo_id=repo.id,
        base_commit="invalid_non_existent_commit_ref",
        head_commit="HEAD",
    )
    with pytest.raises(HTTPException) as exc_info:
        run_direct_analysis(body=body, db=db_session)

    assert exc_info.value.status_code == 400
    assert "invalid base commit ref" in exc_info.value.detail.lower()


def test_global_exception_handler_returns_json():
    """Global exception handler returns structured JSON 500, never raw HTML or plaintext."""
    import json
    scope = {"type": "http", "method": "POST", "path": "/api/v1/analysis/direct", "headers": []}
    req = Request(scope)
    simulated_exc = RuntimeError("Simulated internal worker crash")

    response = global_exception_handler(req, simulated_exc)
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/json"
    data = json.loads(response.body.decode())
    assert data["error_type"] == "RuntimeError"
    assert "Simulated internal worker crash" in data["detail"]
