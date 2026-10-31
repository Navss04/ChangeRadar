"""Tests for database models and schema creation using SQLite in-memory."""

import pytest
from datetime import datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (
    User,
    Repository,
    CodeSymbol,
    Dependency,
    CodeChunk,
    AnalysisJob,
    ImpactFinding,
    Feedback,
)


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
    # Verify all 8 tables are created
    tables = Base.metadata.tables.keys()
    assert "users" in tables
    assert "repositories" in tables
    assert "code_symbols" in tables
    assert "dependencies" in tables
    assert "code_chunks" in tables
    assert "analysis_jobs" in tables
    assert "impact_findings" in tables
    assert "feedback" in tables


def test_insert_and_query_repository(db_session):
    user = User(email="dev@example.com", name="Test Developer")
    db_session.add(user)
    db_session.commit()

    repo = Repository(
        user_id=user.id,
        name="test-repo",
        url="https://github.com/example/test-repo",
        local_path="/tmp/test-repo",
    )
    db_session.add(repo)
    db_session.commit()

    queried_repo = db_session.query(Repository).filter_by(name="test-repo").first()
    assert queried_repo is not None
    assert queried_repo.user_id == user.id
    assert queried_repo.status == "pending"


def test_insert_code_symbols_and_dependency(db_session):
    user = User(email="coder@example.com", name="Coder")
    db_session.add(user)
    db_session.commit()

    repo = Repository(user_id=user.id, name="dep-repo", url="https://github.com/example/dep")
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
    user = User(email="analyst@example.com", name="Analyst")
    db_session.add(user)
    db_session.commit()

    repo = Repository(user_id=user.id, name="job-repo", url="https://github.com/example/job")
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
