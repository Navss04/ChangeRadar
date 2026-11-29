"""Unit and integration tests for Phase 19.1: Secure GitHub Authentication and REST API Client.

All tests use httpx.MockTransport to execute 100% deterministically and offline
without making external network calls or requiring live GitHub API credentials.
"""

import json
import pytest
import httpx

from app.core.exceptions import (
    GitHubAPIError,
    GitHubAuthenticationError,
    GitHubPermissionError,
    GitHubRateLimitExceededError,
    GitHubResourceNotFoundError,
)
from app.services.github_auth import (
    AnonymousAuthProvider,
    GitHubAppAuthProvider,
    TokenAuthProvider,
    mask_secret,
    resolve_auth_provider,
)
from app.services.github_client import GitHubClient, get_github_client
import app.services.github_service as github_service


# --- 1. Authentication Provider Tests ---


def test_token_auth_provider_headers_and_masking():
    token = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"
    provider = TokenAuthProvider(token)

    assert provider.is_authenticated() is True
    assert provider.get_auth_type() == "token"
    assert provider.get_auth_headers() == {"Authorization": f"Bearer {token}"}

    masked = provider.get_masked_identifier()
    assert "ghp_" in masked
    assert "wxyz" in masked
    assert "1234567890abcdef" not in masked  # Secret body must be masked
    assert "TokenAuthProvider" in repr(provider)


def test_token_auth_provider_empty_token_raises():
    with pytest.raises(ValueError, match="non-empty string"):
        TokenAuthProvider("")
    with pytest.raises(ValueError, match="non-empty string"):
        TokenAuthProvider("   ")


def test_anonymous_auth_provider():
    provider = AnonymousAuthProvider()
    assert provider.is_authenticated() is False
    assert provider.get_auth_type() == "anonymous"
    assert provider.get_auth_headers() == {}
    assert provider.get_masked_identifier() == "anonymous"


def test_github_app_auth_provider_interface():
    provider = GitHubAppAuthProvider(app_id="12345", private_key="-----BEGIN RSA PRIVATE KEY-----...")
    assert provider.is_authenticated() is True
    assert provider.get_auth_type() == "github_app"
    assert "app_id=12345" in provider.get_masked_identifier()

    # Before installation token is minted
    assert provider.get_auth_headers() == {"Authorization": "Bearer "}

    # After installation token is set
    provider.set_installation_token("ghs_installation_token_abc123")
    assert provider.get_auth_headers() == {"Authorization": "Bearer ghs_installation_token_abc123"}


def test_resolve_auth_provider(monkeypatch):
    # Explicit token
    p1 = resolve_auth_provider(token="ghp_explicit123456")
    assert isinstance(p1, TokenAuthProvider)
    assert p1.get_auth_headers()["Authorization"] == "Bearer ghp_explicit123456"

    # From app settings
    monkeypatch.setattr("app.config.settings.GITHUB_TOKEN", "ghp_settings_token_xyz")
    p2 = resolve_auth_provider()
    assert isinstance(p2, TokenAuthProvider)
    assert p2.get_auth_headers()["Authorization"] == "Bearer ghp_settings_token_xyz"

    # Anonymous fallback when settings.GITHUB_TOKEN is empty
    monkeypatch.setattr("app.config.settings.GITHUB_TOKEN", "")
    monkeypatch.setattr("app.config.settings.GITHUB_APP_ID", "")
    p3 = resolve_auth_provider()
    assert isinstance(p3, AnonymousAuthProvider)


def test_mask_secret():
    assert mask_secret("") == "<none>"
    assert mask_secret(None) == "<none>"
    assert mask_secret("short") == "********"
    assert mask_secret("ghp_9876543210abcdefghij") == "ghp_****ghij"


# --- 2. GitHub REST API Client Verification & Error Handling Tests ---


def test_verify_authentication_success():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/user"
        assert request.headers.get("authorization") == "Bearer ghp_test_token_12345"
        return httpx.Response(
            200,
            json={"login": "octocat", "id": 583231, "name": "The Octocat"},
            headers={"x-oauth-scopes": "repo, read:org", "x-ratelimit-remaining": "4999"},
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_test_token_12345"),
        transport=transport,
    )

    result = client.verify_authentication()
    assert result["authenticated"] is True
    assert result["login"] == "octocat"
    assert result["scopes"] == ["repo", "read:org"]
    assert client.last_rate_remaining == 4999


def test_verify_authentication_anonymous():
    client = GitHubClient(auth_provider=AnonymousAuthProvider())
    result = client.verify_authentication()
    assert result["authenticated"] is False
    assert result["auth_type"] == "anonymous"
    assert result["login"] is None


def test_github_client_authentication_failure_401():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"message": "Bad credentials", "documentation_url": "https://docs.github.com/rest"},
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_bad_token"),
        transport=transport,
    )

    with pytest.raises(GitHubAuthenticationError) as exc_info:
        client.verify_authentication()
    assert exc_info.value.status_code == 401
    assert "Bad credentials" in exc_info.value.response_body


def test_github_client_rate_limit_403():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"message": "API rate limit exceeded for user ID 12345."},
            headers={
                "x-ratelimit-limit": "60",
                "x-ratelimit-remaining": "0",
                "x-ratelimit-reset": "1700000000",
                "retry-after": "120",
            },
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(auth_provider=AnonymousAuthProvider(), transport=transport)

    with pytest.raises(GitHubRateLimitExceededError) as exc_info:
        client.get_repository("psf", "requests")
    assert exc_info.value.status_code == 403
    assert exc_info.value.reset_timestamp == 1700000000
    assert exc_info.value.retry_after == 120


def test_github_client_rate_limit_429():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"message": "Too many requests."},
            headers={"retry-after": "60"},
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(auth_provider=TokenAuthProvider("ghp_token"), transport=transport)

    with pytest.raises(GitHubRateLimitExceededError) as exc_info:
        client.get_pull_request("owner", "repo", 42)
    assert exc_info.value.status_code == 429
    assert exc_info.value.retry_after == 60


def test_github_client_permission_denied_403():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"message": "Resource not accessible by integration"},
            headers={"x-ratelimit-remaining": "4500"},
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(auth_provider=TokenAuthProvider("ghp_token"), transport=transport)

    with pytest.raises(GitHubPermissionError) as exc_info:
        client.get_repository("private-org", "secret-repo")
    assert exc_info.value.status_code == 403
    assert "Resource not accessible" in exc_info.value.response_body


def test_github_client_resource_not_found_404():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(auth_provider=AnonymousAuthProvider(), transport=transport)

    with pytest.raises(GitHubResourceNotFoundError) as exc_info:
        client.get_repository("nonexistent", "repo")
    assert exc_info.value.status_code == 404


def test_github_client_transient_retry_success():
    attempts = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(502, text="Bad Gateway")
        return httpx.Response(
            200,
            json={"id": 1, "name": "requests", "full_name": "psf/requests", "default_branch": "main"},
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(
        auth_provider=AnonymousAuthProvider(),
        transport=transport,
        max_retries=2,
    )

    repo = client.get_repository("psf", "requests")
    assert attempts == 2
    assert repo["full_name"] == "psf/requests"
    assert repo["default_branch"] == "main"


def test_github_client_timeout_handling():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("Connection timed out", request=request)

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(
        auth_provider=AnonymousAuthProvider(),
        transport=transport,
        timeout=5.0,
        max_retries=1,
    )

    with pytest.raises(GitHubAPIError, match="timed out"):
        client.get_repository("psf", "requests")


# --- 3. Resource API Endpoint Tests ---


def test_github_client_get_repository():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/facebook/react"
        return httpx.Response(
            200,
            json={
                "id": 10270250,
                "name": "react",
                "full_name": "facebook/react",
                "private": False,
                "default_branch": "main",
                "clone_url": "https://github.com/facebook/react.git",
                "html_url": "https://github.com/facebook/react",
                "archived": False,
                "open_issues_count": 1200,
                "permissions": {"admin": False, "push": False, "pull": True},
            },
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(transport=transport)
    repo = client.get_repository("facebook", "react")

    assert repo["name"] == "react"
    assert repo["full_name"] == "facebook/react"
    assert repo["private"] is False
    assert repo["default_branch"] == "main"
    assert repo["clone_url"] == "https://github.com/facebook/react.git"


def test_github_client_get_pull_request():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/owner/repo/pulls/101"
        return httpx.Response(
            200,
            json={
                "number": 101,
                "title": "feat: optimize database indexing",
                "state": "open",
                "body": "Detailed PR explanation",
                "user": {"login": "alice"},
                "base": {"ref": "main", "sha": "1111111111111111111111111111111111111111"},
                "head": {"ref": "feature/idx", "sha": "2222222222222222222222222222222222222222"},
                "mergeable": True,
                "draft": False,
                "html_url": "https://github.com/owner/repo/pull/101",
            },
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(transport=transport)
    pr = client.get_pull_request("owner", "repo", 101)

    assert pr["number"] == 101
    assert pr["title"] == "feat: optimize database indexing"
    assert pr["author"] == "alice"
    assert pr["base_ref"] == "main"
    assert pr["base_sha"] == "1111111111111111111111111111111111111111"
    assert pr["head_ref"] == "feature/idx"
    assert pr["head_sha"] == "2222222222222222222222222222222222222222"
    assert pr["mergeable"] is True
    assert pr["draft"] is False


def test_github_client_list_pull_requests():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/owner/repo/pulls"
        assert "state=open" in str(request.url.query)
        return httpx.Response(
            200,
            json=[
                {
                    "number": 1,
                    "title": "PR 1",
                    "state": "open",
                    "user": {"login": "bob"},
                    "base": {"ref": "main", "sha": "aaa"},
                    "head": {"ref": "patch-1", "sha": "bbb"},
                },
                {
                    "number": 2,
                    "title": "PR 2",
                    "state": "open",
                    "user": {"login": "carol"},
                    "base": {"ref": "main", "sha": "aaa"},
                    "head": {"ref": "patch-2", "sha": "ccc"},
                },
            ],
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(transport=transport)
    prs = client.list_pull_requests("owner", "repo", state="open")

    assert len(prs) == 2
    assert prs[0]["number"] == 1
    assert prs[0]["author"] == "bob"
    assert prs[1]["number"] == 2
    assert prs[1]["author"] == "carol"


def test_github_client_get_commit():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/owner/repo/commits/abc1234"
        return httpx.Response(
            200,
            json={
                "sha": "abc1234567890abcdef1234567890abcdef123456",
                "commit": {
                    "message": "fix: resolve deadlock in connection pool",
                    "author": {"name": "Dave", "date": "2026-11-17T10:00:00Z"},
                },
                "html_url": "https://github.com/owner/repo/commit/abc1234",
                "parents": [{"sha": "parent123"}],
            },
        )

    transport = httpx.MockTransport(mock_handler)
    client = GitHubClient(transport=transport)
    commit = client.get_commit("owner", "repo", "abc1234")

    assert commit["sha"] == "abc1234567890abcdef1234567890abcdef123456"
    assert "resolve deadlock" in commit["message"]
    assert commit["author_name"] == "Dave"
    assert commit["parents"] == ["parent123"]


def test_github_service_reexports():
    """Verify that existing and new functions are cleanly available through github_service."""
    # Existing functions
    assert callable(github_service.validate_repo_url)
    assert callable(github_service.is_private_or_local_host)
    assert callable(github_service.parse_repo_info)
    assert callable(github_service.inspect_remote_repository)

    # Phase 19 re-exports
    assert hasattr(github_service, "GitHubClient")
    assert hasattr(github_service, "get_github_client")
    assert hasattr(github_service, "TokenAuthProvider")
    assert hasattr(github_service, "AnonymousAuthProvider")
    assert hasattr(github_service, "GitHubAppAuthProvider")
    assert hasattr(github_service, "resolve_auth_provider")

    client = github_service.get_github_client(token="ghp_sample")
    assert isinstance(client, GitHubClient)
    assert isinstance(client.auth_provider, TokenAuthProvider)
