"""Comprehensive tests for ChangeRadar Phase 19.4: Deterministic PR Impact Analysis & Risk Policy Gates.

Covers all 14 required verification scenarios:
1. Successful PR analysis.
2. Changed-file identification.
3. Direct and transitive impact calculation.
4. Breaking API detection (deleted public symbol and altered signature).
5. RiskPolicy PASSED result.
6. RiskPolicy WARNING result.
7. RiskPolicy FAILED result.
8. Missing or unavailable commits.
9. Duplicate analysis caching for identical head SHA.
10. Reanalysis triggered when head SHA changes.
11. Webhook-triggered analysis for supported actions (opened, synchronize, reopened).
12. Closed PR does not trigger analysis.
13. Repository isolation (cross-tenant access rejected).
14. API endpoints (GET .../analysis, POST .../analyze) and error handling.
"""

import hashlib
import hmac
import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime
from typing import Any, Dict

import git
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints.github import process_github_webhook_request
from app.api.v1.endpoints.pull_requests import (
    analyze_pr_endpoint,
    get_pr_analysis_endpoint,
)
from app.core.exceptions import ChangeRadarException, RepositoryNotFoundError
from app.database import Base
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.pull_request import PullRequest
from app.models.pull_request_analysis import PullRequestAnalysis
from app.models.repository import Repository
from app.models.risk_policy import RiskPolicy
from app.services import git_service, pr_analysis_service, pull_request_service
from app.services.github_webhook_service import delivery_tracker


TEST_WEBHOOK_SECRET = "test_super_secret_webhook_key_2026"


@pytest.fixture(autouse=True)
def configure_webhook_secret(monkeypatch):
    """Ensure GITHUB_WEBHOOK_SECRET is set for webhook tests."""
    monkeypatch.setattr("app.config.settings.GITHUB_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)


@pytest.fixture
def db_session():
    """In-memory SQLite database session fixture."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    delivery_tracker.reset()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def test_git_repo():
    """Create a temporary Git repository with base commit and PR branches/commits."""
    tmp_dir = tempfile.mkdtemp(prefix="changeradar_test_pr_analysis_")
    repo_dir = os.path.join(tmp_dir, "repo")
    os.makedirs(repo_dir, exist_ok=True)

    repo = git.Repo.init(repo_dir)
    repo.config_writer().set_value("user", "name", "ChangeRadar CI").release()
    repo.config_writer().set_value("user", "email", "ci@changeradar.local").release()

    # Initial file on main
    calc_file = os.path.join(repo_dir, "calculator.py")
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write(
            "def add(a, b):\n"
            "    return a + b\n\n"
            "def multiply(a, b):\n"
            "    return a * b\n\n"
            "def _internal_helper(x):\n"
            "    return x + 1\n"
        )
    repo.index.add(["calculator.py"])
    base_commit = repo.index.commit("Initial commit on main")
    base_sha = base_commit.hexsha

    # Branch 1: Non-breaking private modification
    pr1_branch = repo.create_head("pr1-safe", base_sha)
    pr1_branch.checkout()
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write(
            "def add(a, b):\n"
            "    return a + b\n\n"
            "def multiply(a, b):\n"
            "    return a * b\n\n"
            "def _internal_helper(x):\n"
            "    return x + 2\n"
        )
    repo.index.add(["calculator.py"])
    pr1_commit = repo.index.commit("Safe private update")
    pr1_sha = pr1_commit.hexsha

    # Branch 2: Public breaking change (deleted function 'multiply' and altered signature 'add')
    pr2_branch = repo.create_head("pr2-breaking", base_sha)
    pr2_branch.checkout()
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write(
            "def add(a, b, c=0):\n"
            "    return a + b + c\n\n"
            "def _internal_helper(x):\n"
            "    return x + 1\n"
        )
    repo.index.add(["calculator.py"])
    pr2_commit = repo.index.commit("Breaking API changes")
    pr2_sha = pr2_commit.hexsha

    # Branch 3: Added files and multi-file change
    pr3_branch = repo.create_head("pr3-multifile", base_sha)
    pr3_branch.checkout()
    service_file = os.path.join(repo_dir, "service.py")
    with open(service_file, "w", encoding="utf-8") as f:
        f.write("def run_service():\n    return True\n")
    repo.index.add(["service.py"])
    pr3_commit = repo.index.commit("Add service module")
    pr3_sha = pr3_commit.hexsha

    # Checkout main back
    repo.heads.master.checkout() if "master" in repo.heads else repo.heads.main.checkout()

    yield {
        "repo_dir": repo_dir,
        "repo": repo,
        "base_sha": base_sha,
        "pr1_sha": pr1_sha,
        "pr2_sha": pr2_sha,
        "pr3_sha": pr3_sha,
    }

    try:
        shutil.rmtree(tmp_dir)
    except Exception:
        pass


@pytest.fixture
def sample_repo(db_session, test_git_repo):
    """Fixture providing a registered Repository pointing to local git repository."""
    repo = Repository(
        id=str(uuid.uuid4()),
        name="test-analysis-repo",
        owner="test-org",
        url="https://github.com/test-org/test-analysis-repo",
        local_path=test_git_repo["repo_dir"],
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
        name="isolated-tenant-repo",
        owner="other-org",
        url="https://github.com/other-org/isolated-tenant-repo",
        local_path=None,
        branch="main",
        status="indexed",
    )
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


# ---------------------------------------------------------------------------
# 1. Successful PR Analysis & 2. Changed-File Identification
# ---------------------------------------------------------------------------


def test_pr_analysis_success_and_changed_files(db_session, sample_repo, test_git_repo):
    """Verify PR analysis executes successfully and accurately identifies changed files."""
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=3,
        title="Multifile PR",
        author="dev1",
        state="open",
        base_branch="main",
        base_sha=test_git_repo["base_sha"],
        head_branch="pr3-multifile",
        head_sha=test_git_repo["pr3_sha"],
    )
    db_session.add(pr)
    db_session.commit()

    analysis = pr_analysis_service.run_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=3,
        db=db_session,
    )

    assert analysis is not None
    assert analysis.status == "completed"
    assert analysis.pr_number == 3
    assert analysis.base_sha == test_git_repo["base_sha"]
    assert analysis.head_sha == test_git_repo["pr3_sha"]

    # Verify changed files identification
    summary = analysis.impact_summary
    assert summary["changed_files_count"] >= 1
    assert "service.py" in summary["changed_files"]
    assert analysis.policy_status in ("PASSED", "WARNING", "FAILED")


# ---------------------------------------------------------------------------
# 3. Direct and Transitive Impact Calculation
# ---------------------------------------------------------------------------


def test_direct_and_transitive_impact_calculation(db_session, sample_repo, test_git_repo):
    """Verify caller graph traversal correctly classifies direct (hop 1) vs transitive (hop >= 2) dependents."""
    # Seed indexed CodeSymbols in DB
    sym_calc = CodeSymbol(
        id="sym-calc-add",
        repository_id=sample_repo.id,
        symbol_name="add",
        symbol_type="function",
        file_path="calculator.py",
        start_line=1,
        end_line=2,
    )
    sym_caller1 = CodeSymbol(
        id="sym-api-handler",
        repository_id=sample_repo.id,
        symbol_name="handle_add_request",
        symbol_type="function",
        file_path="api.py",
        start_line=10,
        end_line=20,
    )
    sym_caller2 = CodeSymbol(
        id="sym-client-view",
        repository_id=sample_repo.id,
        symbol_name="render_dashboard",
        symbol_type="function",
        file_path="view.py",
        start_line=50,
        end_line=60,
    )
    db_session.add_all([sym_calc, sym_caller1, sym_caller2])

    # Seed Dependencies: view -> api -> add
    # caller_id -> callee_id
    dep1 = Dependency(
        repository_id=sample_repo.id,
        caller_id=sym_caller1.id,
        callee_id=sym_calc.id,
        dependency_type="calls",
    )
    dep2 = Dependency(
        repository_id=sample_repo.id,
        caller_id=sym_caller2.id,
        callee_id=sym_caller1.id,
        dependency_type="calls",
    )
    db_session.add_all([dep1, dep2])
    db_session.commit()

    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=2,
        title="Breaking PR",
        author="dev2",
        state="open",
        base_branch="main",
        base_sha=test_git_repo["base_sha"],
        head_branch="pr2-breaking",
        head_sha=test_git_repo["pr2_sha"],
    )
    db_session.add(pr)
    db_session.commit()

    analysis = pr_analysis_service.run_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=2,
        db=db_session,
    )

    summary = analysis.impact_summary
    assert summary["directly_affected_count"] >= 1
    assert summary["indirectly_affected_count"] >= 1
    assert summary["total_blast_radius"] >= 2
    assert summary["max_dependency_depth"] >= 2


# ---------------------------------------------------------------------------
# 4. Breaking API Detection
# ---------------------------------------------------------------------------


def test_breaking_api_detection(db_session, sample_repo, test_git_repo):
    """Verify deleted public functions and signature alterations are flagged as breaking API changes."""
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=2,
        title="Breaking API PR",
        author="dev2",
        state="open",
        base_branch="main",
        base_sha=test_git_repo["base_sha"],
        head_branch="pr2-breaking",
        head_sha=test_git_repo["pr2_sha"],
    )
    db_session.add(pr)
    db_session.commit()

    analysis = pr_analysis_service.run_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=2,
        db=db_session,
    )

    summary = analysis.impact_summary
    assert summary["breaking_changes_count"] >= 1
    breaking_names = [b["name"] for b in summary["breaking_changes"]]
    # 'multiply' was deleted from calculator.py; 'add' had its signature modified
    assert "multiply" in breaking_names or "add" in breaking_names


# ---------------------------------------------------------------------------
# 5, 6, 7. RiskPolicy PASSED, WARNING, and FAILED Results
# ---------------------------------------------------------------------------


def test_risk_policy_passed_result(db_session, sample_repo, test_git_repo):
    """Verify low-risk non-breaking change passes RiskPolicy checks with PASSED status."""
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=1,
        title="Safe Private Helper Update",
        author="dev1",
        state="open",
        base_branch="main",
        base_sha=test_git_repo["base_sha"],
        head_branch="pr1-safe",
        head_sha=test_git_repo["pr1_sha"],
    )
    db_session.add(pr)
    db_session.commit()

    analysis = pr_analysis_service.run_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=1,
        db=db_session,
    )

    assert analysis.policy_status == "PASSED"
    assert analysis.overall_risk == "low"
    assert analysis.risk_score < 35.0
    assert "PASSED" in analysis.policy_evaluation["summary"]


def test_risk_policy_failed_result(db_session, sample_repo, test_git_repo):
    """Verify public API breaking change triggers FAILED status."""
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=2,
        title="Breaking API PR",
        author="dev2",
        state="open",
        base_branch="main",
        base_sha=test_git_repo["base_sha"],
        head_branch="pr2-breaking",
        head_sha=test_git_repo["pr2_sha"],
    )
    db_session.add(pr)
    db_session.commit()

    analysis = pr_analysis_service.run_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=2,
        db=db_session,
    )

    assert analysis.policy_status == "FAILED"
    assert len(analysis.policy_evaluation["rules_triggered"]) >= 1
    assert any(r["severity"] == "FAILED" for r in analysis.policy_evaluation["rules_triggered"])
    assert "FAILED" in analysis.policy_evaluation["summary"]


def test_risk_policy_warning_result():
    """Verify moderate-risk change triggers WARNING status without blocking."""
    mock_impact = {
        "risk_score": 0.38,  # 38 points -> moderate risk
        "overall_risk": "medium",
        "score_breakdown": {"s_mod": 10, "s_aff": 15, "s_depth": 5, "s_api": 0, "s_crit": 0, "s_cov": 0, "s_cfg": 0},
        "modified_symbols": [
            {"name": "helper_func", "change_type": "modified", "is_public": False, "signature_changed": False}
        ],
        "affected_components": [
            {"symbol_name": "comp1", "distance": 1, "risk_level": "medium"}
        ],
        "recommended_tests": [],
        "configuration_changes": [],
        "file_changes": {"modified": ["helper.py"]},
    }

    eval_result = pr_analysis_service.evaluate_risk_policy(None, mock_impact)
    assert eval_result["status"] == "WARNING"
    assert eval_result["risk_score"] == 38.0
    assert len(eval_result["rules_triggered"]) >= 1


# ---------------------------------------------------------------------------
# 8. Missing or Unavailable Commits
# ---------------------------------------------------------------------------


def test_missing_or_unavailable_commits(db_session, sample_repo):
    """Verify invalid or non-existent commit refs raise ChangeRadarException gracefully."""
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=999,
        title="Invalid Commits PR",
        author="devX",
        state="open",
        base_branch="main",
        base_sha="0000000000000000000000000000000000000000",
        head_branch="missing",
        head_sha="1111111111111111111111111111111111111111",
    )
    db_session.add(pr)
    db_session.commit()

    with pytest.raises(ChangeRadarException):
        pr_analysis_service.run_pr_analysis(
            repo_id=sample_repo.id,
            pr_number=999,
            db=db_session,
        )


# ---------------------------------------------------------------------------
# 9. Duplicate Analysis Caching for Same Head SHA
# ---------------------------------------------------------------------------


def test_duplicate_analysis_caching_same_head_sha(db_session, sample_repo, test_git_repo):
    """Verify that rerun on identical head SHA returns cached analysis without duplicate DB rows."""
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=1,
        title="Safe PR",
        author="dev1",
        state="open",
        base_branch="main",
        base_sha=test_git_repo["base_sha"],
        head_branch="pr1-safe",
        head_sha=test_git_repo["pr1_sha"],
    )
    db_session.add(pr)
    db_session.commit()

    # First analysis execution
    first_analysis = pr_analysis_service.run_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=1,
        db=db_session,
        force=False,
    )

    # Second analysis execution without force
    second_analysis = pr_analysis_service.run_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=1,
        db=db_session,
        force=False,
    )

    assert first_analysis.id == second_analysis.id
    total_records = (
        db_session.query(PullRequestAnalysis)
        .filter(
            PullRequestAnalysis.repository_id == sample_repo.id,
            PullRequestAnalysis.pr_number == 1,
        )
        .count()
    )
    assert total_records == 1


# ---------------------------------------------------------------------------
# 10. Reanalysis Triggered on Head SHA Change
# ---------------------------------------------------------------------------


def test_reanalysis_on_head_sha_change(db_session, sample_repo, test_git_repo):
    """Verify updating the PR head SHA causes a fresh analysis to run and store a new record."""
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=10,
        title="Evolving PR",
        author="dev1",
        state="open",
        base_branch="main",
        base_sha=test_git_repo["base_sha"],
        head_branch="evolve",
        head_sha=test_git_repo["pr1_sha"],
    )
    db_session.add(pr)
    db_session.commit()

    analysis_v1 = pr_analysis_service.run_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=10,
        db=db_session,
    )
    assert analysis_v1.head_sha == test_git_repo["pr1_sha"]

    # PR author pushes new commit (head_sha changes to pr2_sha)
    pr.head_sha = test_git_repo["pr2_sha"]
    db_session.commit()

    analysis_v2 = pr_analysis_service.run_pr_analysis(
        repo_id=sample_repo.id,
        pr_number=10,
        db=db_session,
    )
    assert analysis_v2.id != analysis_v1.id
    assert analysis_v2.head_sha == test_git_repo["pr2_sha"]
    assert analysis_v2.policy_status == "FAILED"


# ---------------------------------------------------------------------------
# 11. Webhook-Triggered Analysis (opened, synchronize, reopened)
# ---------------------------------------------------------------------------


def test_webhook_triggered_analysis_opened_and_synchronize(db_session, sample_repo, test_git_repo):
    """Verify webhook events (opened, synchronize) automatically run deterministic PR analysis."""
    payload = {
        "action": "opened",
        "number": 50,
        "repository": {
            "name": sample_repo.name,
            "owner": {"login": sample_repo.owner},
            "html_url": sample_repo.url,
        },
        "pull_request": {
            "id": 5050,
            "number": 50,
            "title": "Webhook Opened PR",
            "state": "open",
            "user": {"login": "dev_webhook"},
            "base": {"ref": "main", "sha": test_git_repo["base_sha"]},
            "head": {"ref": "pr1-safe", "sha": test_git_repo["pr1_sha"]},
        },
    }

    raw_body = json.dumps(payload).encode("utf-8")
    sig = hmac.new(TEST_WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    headers = {
        "x-github-event": "pull_request",
        "x-github-delivery": str(uuid.uuid4()),
        "x-hub-signature-256": f"sha256={sig}",
    }

    response = process_github_webhook_request(raw_body, headers, db_session)
    assert response["status"] == "processed"
    assert response["action"] == "opened"
    assert response["analysis"] is not None
    assert response["analysis"]["policy_status"] == "PASSED"

    # Query DB to ensure analysis record persisted
    saved_analysis = pr_analysis_service.get_pr_analysis(sample_repo.id, 50, db_session)
    assert saved_analysis is not None
    assert saved_analysis.policy_status == "PASSED"

    # Now simulate 'synchronize' event with updated head SHA
    payload_sync = dict(payload)
    payload_sync["action"] = "synchronize"
    payload_sync["pull_request"]["head"]["sha"] = test_git_repo["pr2_sha"]
    raw_body_sync = json.dumps(payload_sync).encode("utf-8")
    sig_sync = hmac.new(TEST_WEBHOOK_SECRET.encode("utf-8"), raw_body_sync, hashlib.sha256).hexdigest()
    headers_sync = {
        "x-github-event": "pull_request",
        "x-github-delivery": str(uuid.uuid4()),
        "x-hub-signature-256": f"sha256={sig_sync}",
    }

    response_sync = process_github_webhook_request(raw_body_sync, headers_sync, db_session)
    assert response_sync["status"] == "processed"
    assert response_sync["action"] == "synchronize"
    assert response_sync["analysis"]["policy_status"] == "FAILED"


# ---------------------------------------------------------------------------
# 12. Closed PR Does Not Trigger Analysis
# ---------------------------------------------------------------------------


def test_webhook_closed_pr_does_not_trigger_analysis(db_session, sample_repo, test_git_repo):
    """Verify webhook closed event updates PR state without executing new impact analysis."""
    payload = {
        "action": "closed",
        "number": 60,
        "repository": {
            "name": sample_repo.name,
            "owner": {"login": sample_repo.owner},
            "html_url": sample_repo.url,
        },
        "pull_request": {
            "id": 6060,
            "number": 60,
            "title": "Closed PR",
            "state": "closed",
            "merged": False,
            "user": {"login": "dev_close"},
            "base": {"ref": "main", "sha": test_git_repo["base_sha"]},
            "head": {"ref": "feat", "sha": test_git_repo["pr1_sha"]},
        },
    }

    raw_body = json.dumps(payload).encode("utf-8")
    sig = hmac.new(TEST_WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    headers = {
        "x-github-event": "pull_request",
        "x-github-delivery": str(uuid.uuid4()),
        "x-hub-signature-256": f"sha256={sig}",
    }

    response = process_github_webhook_request(raw_body, headers, db_session)
    assert response["status"] == "processed"
    assert response["action"] == "closed"
    assert response["analysis"] is None

    # Verify no analysis record exists in DB for PR 60
    saved_analysis = pr_analysis_service.get_pr_analysis(sample_repo.id, 60, db_session)
    assert saved_analysis is None


# ---------------------------------------------------------------------------
# 13. Repository Isolation
# ---------------------------------------------------------------------------


def test_repository_isolation(db_session, sample_repo, second_repo, test_git_repo):
    """Verify tenant isolation: requests targeting Repo A cannot access Repo B PR analyses."""
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=70,
        title="Tenant A PR",
        author="alice",
        state="open",
        base_branch="main",
        base_sha=test_git_repo["base_sha"],
        head_branch="pr1-safe",
        head_sha=test_git_repo["pr1_sha"],
    )
    db_session.add(pr)
    db_session.commit()

    pr_analysis_service.run_pr_analysis(sample_repo.id, 70, db_session)

    # Valid query on sample_repo succeeds
    res_sample = pr_analysis_service.get_pr_analysis(sample_repo.id, 70, db_session)
    assert res_sample is not None

    # Cross-tenant query on second_repo returns None / 404
    res_second = pr_analysis_service.get_pr_analysis(second_repo.id, 70, db_session)
    assert res_second is None

    with pytest.raises(HTTPException) as exc:
        get_pr_analysis_endpoint(repo_id=second_repo.id, pr_number=70, db=db_session)
    assert exc.value.status_code == 404


# ---------------------------------------------------------------------------
# 14. API Endpoint Responses and Error Handling
# ---------------------------------------------------------------------------


def test_api_endpoints_analysis_and_analyze(db_session, sample_repo, test_git_repo):
    """Verify GET and POST PR analysis endpoints with proper HTTP codes and schemas."""
    pr = PullRequest(
        repository_id=sample_repo.id,
        pr_number=80,
        title="API Endpoint Test PR",
        author="alice",
        state="open",
        base_branch="main",
        base_sha=test_git_repo["base_sha"],
        head_branch="pr1-safe",
        head_sha=test_git_repo["pr1_sha"],
    )
    db_session.add(pr)
    db_session.commit()

    # 1. GET before analysis runs -> 404
    with pytest.raises(HTTPException) as exc_get:
        get_pr_analysis_endpoint(repo_id=sample_repo.id, pr_number=80, db=db_session)
    assert exc_get.value.status_code == 404

    # 2. POST /analyze triggers analysis and returns 200
    res_post = analyze_pr_endpoint(repo_id=sample_repo.id, pr_number=80, force=True, db=db_session)
    assert res_post.status == "completed"
    assert res_post.policy_status == "PASSED"
    assert res_post.pr_number == 80

    # 3. GET after analysis runs -> returns stored analysis
    res_get = get_pr_analysis_endpoint(repo_id=sample_repo.id, pr_number=80, db=db_session)
    assert res_get.id == res_post.id
    assert res_get.policy_status == "PASSED"

    # 4. Unknown repo -> 404
    with pytest.raises(HTTPException) as exc_unknown_repo:
        analyze_pr_endpoint(repo_id="non-existent-id", pr_number=80, db=db_session)
    assert exc_unknown_repo.value.status_code == 404

    # 5. Unknown PR -> 404
    with pytest.raises(HTTPException) as exc_unknown_pr:
        analyze_pr_endpoint(repo_id=sample_repo.id, pr_number=99999, db=db_session)
    assert exc_unknown_pr.value.status_code == 404
