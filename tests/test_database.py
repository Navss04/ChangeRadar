"""Tests for database models, schema creation, and repository registration using SQLite in-memory."""

import pytest
from datetime import datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (
    User,
    Repository,
    RepositoryFile,
    CodeSymbol,
    Dependency,
    CodeChunk,
    AnalysisJob,
    ImpactFinding,
    TestResult,
    Feedback,
)
from app.api.v1.endpoints.repositories import create_repository, derive_repo_name
from app.schemas.repository import RepositoryCreate


@pytest.fixture
def db_session():
    # Use SQLite in-memory for testing ORM models and relationships
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def test_schema_creation(db_session):
    # Verify all 10 tables are created
    tables = Base.metadata.tables.keys()
    assert "users" in tables
    assert "repositories" in tables
    assert "repository_files" in tables
    assert "code_symbols" in tables
    assert "dependencies" in tables
    assert "code_chunks" in tables
    assert "analysis_jobs" in tables
    assert "impact_findings" in tables
    assert "test_results" in tables
    assert "feedback" in tables


def test_insert_and_query_repository(db_session):
    repo = Repository(
        name="test-repo",
        url="https://github.com/example/test-repo",
        branch="develop",
        local_path="/tmp/test-repo",
    )
    db_session.add(repo)
    db_session.commit()

    queried_repo = db_session.query(Repository).filter_by(name="test-repo").first()
    assert queried_repo is not None
    assert queried_repo.branch == "develop"
    assert queried_repo.status == "pending"


def test_derive_repo_name():
    assert derive_repo_name("https://github.com/psf/requests") == "requests"
    assert derive_repo_name("https://github.com/psf/requests.git") == "requests"
    assert derive_repo_name("https://github.com/owner/sample-repo/") == "sample-repo"


def test_repository_registration_endpoint_logic(db_session):
    # Test registration with just URL and branch (auto name inference, nullable user)
    body = RepositoryCreate(
        url="https://github.com/psf/requests",
        branch="main",
    )
    repo = create_repository(body=body, db=db_session)
    assert repo.id is not None
    assert repo.name == "requests"
    assert repo.branch == "main"
    assert repo.status == "pending"

    # Query back from DB
    queried = db_session.query(Repository).filter_by(id=repo.id).first()
    assert queried is not None
    assert queried.name == "requests"


def test_insert_and_query_repository_files(db_session):
    repo = Repository(name="files-repo", url="https://github.com/example/files")
    db_session.add(repo)
    db_session.commit()

    f1 = RepositoryFile(
        repository_id=repo.id,
        file_path="src/main.py",
        language="python",
        commit_sha="a1b2c3d4",
        content_hash="h12345",
        size_bytes=1024,
    )
    f2 = RepositoryFile(
        repository_id=repo.id,
        file_path="tests/test_main.py",
        language="python",
        commit_sha="a1b2c3d4",
        content_hash="h67890",
        size_bytes=512,
    )
    db_session.add_all([f1, f2])
    db_session.commit()

    files = db_session.query(RepositoryFile).filter_by(repository_id=repo.id).all()
    assert len(files) == 2
    paths = [f.file_path for f in files]
    assert "src/main.py" in paths
    assert "tests/test_main.py" in paths


def test_insert_and_query_test_results(db_session):
    repo = Repository(name="test-res-repo", url="https://github.com/example/tests")
    db_session.add(repo)
    db_session.commit()

    job = AnalysisJob(
        repository_id=repo.id,
        base_commit="HEAD~1",
        head_commit="HEAD",
    )
    db_session.add(job)
    db_session.commit()

    tr = TestResult(
        repository_id=repo.id,
        job_id=job.id,
        test_name="test_calculate_shipping",
        file_path="tests/test_shipping.py",
        status="passed",
        duration_ms=45,
    )
    db_session.add(tr)
    db_session.commit()

    queried_tr = db_session.query(TestResult).filter_by(job_id=job.id).first()
    assert queried_tr is not None
    assert queried_tr.test_name == "test_calculate_shipping"
    assert queried_tr.status == "passed"
    assert queried_tr.duration_ms == 45


def test_insert_code_symbols_and_dependency(db_session):
    repo = Repository(name="dep-repo", url="https://github.com/example/dep")
    db_session.add(repo)
    db_session.commit()

    # Symbol A (caller) and Symbol B (callee)
    sym_a = CodeSymbol(
        repository_id=repo.id,
        file_path="src/main.py",
        symbol_name="caller_func",
        symbol_type="function",
        start_line=10,
        end_line=20,
    )
    sym_b = CodeSymbol(
        repository_id=repo.id,
        file_path="src/utils.py",
        symbol_name="callee_func",
        symbol_type="function",
        start_line=1,
        end_line=5,
    )
    db_session.add_all([sym_a, sym_b])
    db_session.commit()

    dep = Dependency(
        repository_id=repo.id,
        caller_id=sym_a.id,
        callee_id=sym_b.id,
        dependency_type="calls",
    )
    db_session.add(dep)
    db_session.commit()

    queried_dep = db_session.query(Dependency).filter_by(caller_id=sym_a.id).first()
    assert queried_dep is not None
    assert queried_dep.callee_id == sym_b.id


def test_analysis_job_and_finding(db_session):
    repo = Repository(name="job-repo", url="https://github.com/example/job")
    db_session.add(repo)
    db_session.commit()

    sym = CodeSymbol(
        repository_id=repo.id,
        file_path="src/calc.py",
        symbol_name="calculate_tax",
        symbol_type="function",
        start_line=1,
        end_line=10,
    )
    db_session.add(sym)
    db_session.commit()

    job = AnalysisJob(
        repository_id=repo.id,
        base_commit="abc1234",
        head_commit="def5678",
    )
    db_session.add(job)
    db_session.commit()

    finding = ImpactFinding(
        job_id=job.id,
        affected_symbol_id=sym.id,
        impact_type="downstream_call",
        risk_level="high",
        explanation="Function calculate_tax is directly impacted by recent diff.",
        evidence={"call_depth": 1},
    )
    db_session.add(finding)
    db_session.commit()

    queried_finding = db_session.query(ImpactFinding).filter_by(job_id=job.id).first()
    assert queried_finding is not None
    assert queried_finding.risk_level == "high"
    assert queried_finding.evidence["call_depth"] == 1
