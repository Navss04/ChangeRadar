"""Tests for GitHub URL validation and inspection service."""

import pytest
from app.services.github_service import (
    InvalidRepositoryURLError,
    is_private_or_local_host,
    parse_repo_info,
    validate_repo_url,
)


def test_validate_valid_github_urls():
    valid_urls = [
        "https://github.com/psf/requests",
        "https://github.com/psf/requests.git",
        "http://github.com/fastapi/fastapi",
        "https://gitlab.com/owner/project",
        "github.com/pallets/flask",
    ]
    for u in valid_urls:
        validated = validate_repo_url(u)
        assert validated.startswith("http://") or validated.startswith("https://")


def test_reject_dangerous_protocols():
    invalid_urls = [
        "file:///etc/passwd",
        "ftp://example.com/repo",
        "gopher://example.com",
        "javascript:alert(1)",
    ]
    for u in invalid_urls:
        with pytest.raises(InvalidRepositoryURLError):
            validate_repo_url(u)


def test_reject_ssrf_and_localhost():
    dangerous_hosts = [
        "http://localhost/repo",
        "https://127.0.0.1/project.git",
        "http://169.254.169.254/latest/meta-data",
        "http://192.168.1.50/repo",
        "http://10.0.0.1/private",
    ]
    for u in dangerous_hosts:
        with pytest.raises(InvalidRepositoryURLError):
            validate_repo_url(u)


def test_parse_repo_info():
    info = parse_repo_info("https://github.com/psf/requests.git")
    assert info["owner"] == "psf"
    assert info["name"] == "requests"
    assert "github.com" in info["host"]
