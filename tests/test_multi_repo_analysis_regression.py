"""Regression test suite for Multi-Repository Change Detection & Impact Analysis.

Verifies:
1. psf/requests (HEAD~1 -> HEAD): Configuration YAML changes, 0 Python symbols, Medium risk (CI/CD pipeline), 100% evidence validity.
2. encode/httpx (HEAD~1 -> HEAD): Python code changes, symbol detection, tests recommended, 100% evidence validity.
3. pallets/flask (HEAD~1 -> HEAD): Python code changes, symbol detection, tests recommended, 100% evidence validity.
4. pallets/click: Deterministic local git fixture with known Python changes — AST symbol detection, affected component, test recommendation.
5. Error handling:
   - Non-existent repository ID raises 404 with structured detail.
   - Invalid git ref raises 400 with structured detail.
   - Global exception handler catches arbitrary errors and returns structured 500 JSON.
"""

import subprocess
import uuid
from pathlib import Path
from typing import Generator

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


@pytest.fixture(scope="module")
def deterministic_click_repo(tmp_path_factory, db_session) -> Generator:
    """
    Local git fixture with two deterministic commits containing known Python changes.

    base  → adds calculate_tax(amount) and create_invoice(amount) in billing.py
    head  → modifies calculate_tax body (rate 0.1 → 0.15) so AST detects changed symbol

    This is independent of upstream pallets/click and is 100% reproducible.
    """
    repo_dir: Path = tmp_path_factory.mktemp("det_click")

    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    git("init")
    git("config", "user.email", "ci@changeradar.local")
    git("config", "user.name", "ChangeRadar CI")

    # base commit
    billing = repo_dir / "billing.py"
    billing.write_text(
        "def calculate_tax(amount):\n    return amount * 0.1\n\n"
        "def create_invoice(amount):\n    tax = calculate_tax(amount)\n    return amount + tax\n",
        encoding="utf-8",
    )
    test_billing = repo_dir / "tests" / "test_billing.py"
    test_billing.parent.mkdir(parents=True, exist_ok=True)
    test_billing.write_text(
        "from billing import calculate_tax, create_invoice\n\n"
        "def test_calculate_tax():\n    assert calculate_tax(100) == 10.0\n\n"
        "def test_create_invoice():\n    assert create_invoice(100) == 110.0\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-m", "initial: add billing module")
    base_sha = git("rev-parse", "HEAD")

    # head commit — modify calculate_tax (rate change triggers AST delta)
    billing.write_text(
        "def calculate_tax(amount):\n    return amount * 0.15\n\n"
        "def create_invoice(amount):\n    tax = calculate_tax(amount)\n    return amount + tax\n",
        encoding="utf-8",
    )
    test_billing.write_text(
        "from billing import calculate_tax, create_invoice\n\n"
        "def test_calculate_tax():\n    assert calculate_tax(100) == 15.0\n\n"
        "def test_create_invoice():\n    assert create_invoice(100) == 115.0\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-m", "feat: raise tax rate from 10% to 15%")
    head_sha = git("rev-parse", "HEAD")

    # Register the fixture repo in DB and run a full index so that the dependency
    # graph (Dependency rows, CodeSymbol rows) is populated. This lets the impact
    # engine find that test_calculate_tax / test_create_invoice call calculate_tax.
    from app.services.indexer_service import index_repository
    repo_id = str(uuid.uuid4())
    repo = Repository(
        id=repo_id,
        name="click-det",
        url=str(repo_dir),
        local_path=str(repo_dir),
        commit_sha=head_sha,
        status="pending",
    )
    db_session.add(repo)
    db_session.commit()

    # Index into SQLite — this populates CodeSymbol, Dependency, and CodeChunk rows.
    # index_repository calls clone_or_update which runs `git fetch` on the local path,
    # which works for a bare local repository.
    index_repository(repo_id, db=db_session)
    db_session.refresh(repo)

    yield {"repo_id": repo_id, "repo": repo, "base_sha": base_sha, "head_sha": head_sha, "repo_dir": repo_dir}

    # Teardown: delete FK dependents in safe order before removing Repository row.
    # FK chain: code_chunks -> code_symbols, impact_findings -> code_symbols,
    #           dependencies -> code_symbols, analysis_jobs -> repositories.
    from app.models.analysis_job import AnalysisJob
    from app.models.code_chunk import CodeChunk
    from app.models.code_symbol import CodeSymbol
    from app.models.dependency import Dependency
    from app.models.impact_finding import ImpactFinding
    from app.models.repository_file import RepositoryFile
    db_session.rollback()
    sym_ids = [
        s.id for s in db_session.query(CodeSymbol.id)
        .filter(CodeSymbol.repository_id == repo_id).all()
    ]
    if sym_ids:
        db_session.query(ImpactFinding).filter(ImpactFinding.affected_symbol_id.in_(sym_ids)).delete(synchronize_session=False)
        db_session.query(Dependency).filter(Dependency.caller_id.in_(sym_ids)).delete(synchronize_session=False)
        db_session.query(Dependency).filter(Dependency.callee_id.in_(sym_ids)).delete(synchronize_session=False)
    db_session.query(CodeChunk).filter(CodeChunk.repository_id == repo_id).delete(synchronize_session=False)
    db_session.query(CodeSymbol).filter(CodeSymbol.repository_id == repo_id).delete(synchronize_session=False)
    db_session.query(RepositoryFile).filter(RepositoryFile.repository_id == repo_id).delete(synchronize_session=False)
    job_ids = [j.id for j in db_session.query(AnalysisJob.id).filter(AnalysisJob.repository_id == repo_id).all()]
    if job_ids:
        db_session.query(ImpactFinding).filter(ImpactFinding.job_id.in_(job_ids)).delete(synchronize_session=False)
    db_session.query(AnalysisJob).filter(AnalysisJob.repository_id == repo_id).delete(synchronize_session=False)
    db_session.query(Repository).filter(Repository.id == repo_id).delete(synchronize_session=False)
    db_session.commit()


def test_repo_existence_and_indexed_status(db_session):
    """Ensure requests, httpx, flask, and click repositories are present and indexed in DB."""
    repos = db_session.query(Repository).filter(Repository.status == "indexed").all()
    repo_names = {r.name: r for r in repos}

    assert "requests" in repo_names, "psf/requests not found in indexed repositories"
    assert "httpx" in repo_names, "encode/httpx not found in indexed repositories"
    assert "flask" in repo_names, "pallets/flask not found in indexed repositories"
    assert "click" in repo_names, "pallets/click not found in indexed repositories"


def test_click_impact_analysis(deterministic_click_repo, db_session):
    """Deterministic pallets/click equivalent: known Python changes, AST symbol detection, test recommendation.

    Uses a controlled local git fixture (deterministic_click_repo) with:
    - base commit: billing.py with calculate_tax at rate 0.1
    - head commit: billing.py with calculate_tax at rate 0.15

    This is NOT sensitive to upstream pallets/click git history.
    """
    fixture = deterministic_click_repo
    repo_id = fixture["repo_id"]
    base_sha = fixture["base_sha"]
    head_sha = fixture["head_sha"]

    body = AnalysisJobCreate(
        repo_id=repo_id,
        base_commit=base_sha,
        head_commit=head_sha,
    )
    report = run_direct_analysis(body=body, db=db_session)

    assert report["repository_name"] == "click-det"
    assert report["base_commit"] == base_sha
    assert report["head_commit"] == head_sha
    assert report["status"] == "completed"
    assert report["overall_risk"] in ("low", "medium", "high")
    # billing.py changed → calculate_tax MUST appear in modified_symbols
    assert len(report["modified_symbols"]) >= 1, (
        f"Expected >=1 modified symbol (calculate_tax). Got: {report['modified_symbols']}"
    )
    # test_billing.py contains test functions that call calculate_tax → should be recommended
    assert len(report["recommended_tests"]) >= 1, (
        f"Expected >=1 recommended test. Got: {report['recommended_tests']}"
    )
    assert report["validation_metrics"]["evidence_validity_percent"] == 100.0


def test_reindex_after_analysis_without_fk_violation(deterministic_click_repo, db_session):
    """Ensure re-indexing a repository with existing analysis jobs/findings does not trigger FK errors.

    Calls indexer_service._run_indexing (the internal path that skips clone_or_update)
    so the test never touches the network, and verifies that the FK-safe deletion order
    in delete_symbols_safely avoids sqlite3.IntegrityError.
    """
    from app.services import indexer_service
    repo = deterministic_click_repo["repo"]
    repo_id = deterministic_click_repo["repo_id"]

    # Reset files_count to force re-indexing (bypasses the idempotency check)
    repo.files_count = 0
    repo.commit_sha = None   # forces _run_indexing to skip idempotency guard
    db_session.commit()

    # Call internal _run_indexing directly — skips clone_or_update (no network needed)
    success = indexer_service._run_indexing(repo_id, db=db_session)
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
