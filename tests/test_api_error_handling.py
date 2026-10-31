"""Tests for API error handling, exception responses, and status codes."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi import HTTPException

from app.database import Base
from app.api.v1.endpoints.repositories import (
    create_repository,
    get_repository,
    get_repository_summary,
)
from app.schemas.repository import RepositoryCreate
from app.core.exceptions import (
    InvalidRepositoryURLError,
    RemoteRepositoryNotFoundError,
    BranchNotFoundError,
    CloneError,
    RepositoryNotFoundError,
)


@pytest.fixture
def test_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def test_create_repository_rejects_ssrf(test_db):
    """Ensure localhost and SSRF attempts raise InvalidRepositoryURLError."""
    for bad_url in [
        "http://localhost/repo",
        "https://127.0.0.1/project.git",
        "file:///etc/passwd",
        "http://169.254.169.254/latest",
    ]:
        with pytest.raises(InvalidRepositoryURLError):
            create_repository(RepositoryCreate(url=bad_url), test_db)


def test_get_nonexistent_repository_raises_404(test_db):
    """Ensure querying missing repository returns HTTP 404."""
    with pytest.raises(HTTPException) as exc_info:
        get_repository("missing-id-12345", test_db)
    assert exc_info.value.status_code == 404


def test_get_nonexistent_summary_raises_404(test_db):
    """Ensure summary for missing repository returns HTTP 404."""
    with pytest.raises(HTTPException) as exc_info:
        get_repository_summary("missing-id-12345", test_db)
    assert exc_info.value.status_code == 404


def test_custom_exception_types():
    """Ensure custom exceptions have informative messages without internal traces."""
    e1 = RemoteRepositoryNotFoundError("https://github.com/nonexistent/fake-repo-xyz")
    assert "was not found" in e1.message

    e2 = BranchNotFoundError("dev-branch", "https://github.com/psf/requests")
    assert "Branch 'dev-branch' does not exist" in e2.message

    e3 = CloneError("Git execution timeout")
    assert "Git execution timeout" in e3.message

    e4 = RepositoryNotFoundError("repo-99")
    assert "repo-99" in e4.message
