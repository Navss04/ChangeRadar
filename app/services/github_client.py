"""Secure GitHub REST API Client for ChangeRadar (Phase 19.1).

Handles authentication, error mapping, rate limiting, and core repository/PR inspection
using httpx with zero LLM dependencies and backend-only credentials.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import httpx

from app.config import settings
from app.core.exceptions import (
    GitHubAPIError,
    GitHubAuthenticationError,
    GitHubPermissionError,
    GitHubRateLimitExceededError,
    GitHubResourceNotFoundError,
)
from app.services.github_auth import (
    GitHubAuthProvider,
    TokenAuthProvider,
    resolve_auth_provider,
)

logger = logging.getLogger(__name__)


class GitHubClient:
    """Secure, resilient GitHub REST API client using httpx."""

    GITHUB_API_VERSION = "2022-11-28"

    def __init__(
        self,
        auth_provider: Optional[GitHubAuthProvider] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.auth_provider = auth_provider or resolve_auth_provider()
        self.base_url = (base_url or settings.GITHUB_API_URL).rstrip("/")
        self.timeout = float(timeout if timeout is not None else settings.GITHUB_TIMEOUT_SECONDS)
        self.max_retries = int(max_retries if max_retries is not None else settings.GITHUB_MAX_RETRIES)
        self._transport = transport
        self._client: Optional[httpx.Client] = None

        # Rate limit tracking
        self.last_rate_limit: Optional[int] = None
        self.last_rate_remaining: Optional[int] = None
        self.last_rate_reset: Optional[int] = None

    def _get_client(self) -> httpx.Client:
        if self._client is None or self._client.is_closed:
            headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": self.GITHUB_API_VERSION,
                "User-Agent": "ChangeRadar-CI/1.0",
            }
            auth_headers = self.auth_provider.get_auth_headers()
            headers.update(auth_headers)

            self._client = httpx.Client(
                base_url=self.base_url,
                headers=headers,
                timeout=self.timeout,
                transport=self._transport,
                follow_redirects=True,
            )
        return self._client

    def close(self) -> None:
        """Close the underlying HTTP client session."""
        if self._client is not None and not self._client.is_closed:
            self._client.close()
            self._client = None

    def __enter__(self) -> "GitHubClient":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _record_rate_limit_headers(self, headers: httpx.Headers) -> None:
        """Extract and record rate-limit headers from GitHub response."""
        try:
            if "x-ratelimit-limit" in headers:
                self.last_rate_limit = int(headers["x-ratelimit-limit"])
            if "x-ratelimit-remaining" in headers:
                self.last_rate_remaining = int(headers["x-ratelimit-remaining"])
            if "x-ratelimit-reset" in headers:
                self.last_rate_reset = int(headers["x-ratelimit-reset"])
        except (ValueError, TypeError):
            pass

    def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_data: Optional[Dict[str, Any]] = None,
        retry_transient: bool = True,
    ) -> httpx.Response:
        """Execute HTTP request with authentication, error mapping, and transient retry."""
        client = self._get_client()
        clean_path = "/" + path.lstrip("/")

        max_attempts = (self.max_retries + 1) if retry_transient else 1

        for attempt in range(max_attempts):
            try:
                response = client.request(
                    method=method.upper(),
                    url=clean_path,
                    params=params,
                    json=json_data,
                )
                self._record_rate_limit_headers(response.headers)

                # Retry transient 5xx server errors
                if response.status_code in (500, 502, 503, 504) and attempt < (max_attempts - 1):
                    sleep_time = 0.25 * (2**attempt)
                    logger.warning(
                        "GitHub API returned HTTP %s on %s %s. Retrying in %.2fs (attempt %d/%d)...",
                        response.status_code,
                        method,
                        clean_path,
                        sleep_time,
                        attempt + 1,
                        max_attempts,
                    )
                    time.sleep(sleep_time)
                    continue

                # Handle specific HTTP status codes
                if response.status_code == 401:
                    raise GitHubAuthenticationError(
                        f"GitHub authentication failed (HTTP 401) on {method} {clean_path}: {response.text[:200]}",
                        status_code=401,
                        response_body=response.text,
                    )

                if response.status_code == 403:
                    is_rate_limited = (
                        self.last_rate_remaining == 0
                        or "rate limit" in response.text.lower()
                        or "secondary rate limit" in response.text.lower()
                    )
                    if is_rate_limited:
                        retry_after = (
                            int(response.headers.get("retry-after", 0))
                            if "retry-after" in response.headers
                            else None
                        )
                        raise GitHubRateLimitExceededError(
                            f"GitHub API rate limit exceeded on {method} {clean_path}",
                            reset_timestamp=self.last_rate_reset,
                            retry_after=retry_after,
                            status_code=403,
                            response_body=response.text,
                        )
                    raise GitHubPermissionError(
                        f"GitHub permission denied (HTTP 403) on {method} {clean_path}: {response.text[:200]}",
                        status_code=403,
                        response_body=response.text,
                    )

                if response.status_code == 404:
                    raise GitHubResourceNotFoundError(
                        f"GitHub resource not found (HTTP 404) at {clean_path}",
                        status_code=404,
                        response_body=response.text,
                    )

                if response.status_code == 429:
                    retry_after = (
                        int(response.headers.get("retry-after", 0))
                        if "retry-after" in response.headers
                        else None
                    )
                    raise GitHubRateLimitExceededError(
                        f"GitHub API rate limit (HTTP 429) hit on {clean_path}",
                        reset_timestamp=self.last_rate_reset,
                        retry_after=retry_after,
                        status_code=429,
                        response_body=response.text,
                    )

                if response.is_error:
                    raise GitHubAPIError(
                        f"GitHub API error (HTTP {response.status_code}) on {method} {clean_path}: {response.text[:250]}",
                        status_code=response.status_code,
                        response_body=response.text,
                    )

                return response

            except (httpx.TimeoutException,) as exc:
                if attempt < (max_attempts - 1):
                    time.sleep(0.25 * (2**attempt))
                    continue
                raise GitHubAPIError(
                    f"GitHub API request timed out after {self.timeout}s on {method} {clean_path}"
                ) from exc
            except (httpx.NetworkError,) as exc:
                if attempt < (max_attempts - 1):
                    time.sleep(0.25 * (2**attempt))
                    continue
                raise GitHubAPIError(
                    f"GitHub network connection error on {method} {clean_path}: {exc}"
                ) from exc

        # Fallback if loop exits without returning or raising
        raise GitHubAPIError(f"GitHub request failed after {max_attempts} attempts on {method} {clean_path}")

    # --- Core Operations (Phase 19.1) ---

    def verify_authentication(self) -> Dict[str, Any]:
        """Verify GitHub authentication status and return identity and scopes."""
        if not self.auth_provider.is_authenticated():
            return {
                "authenticated": False,
                "auth_type": "anonymous",
                "login": None,
                "scopes": [],
                "identifier": "anonymous",
            }

        response = self._request("GET", "/user")
        data = response.json()

        # Parse OAuth scopes from response headers if present
        scopes_header = response.headers.get("x-oauth-scopes", "")
        scopes = [s.strip() for s in scopes_header.split(",") if s.strip()]

        return {
            "authenticated": True,
            "auth_type": self.auth_provider.get_auth_type(),
            "login": data.get("login"),
            "id": data.get("id"),
            "name": data.get("name"),
            "scopes": scopes,
            "identifier": self.auth_provider.get_masked_identifier(),
        }

    def get_rate_limit(self) -> Dict[str, Any]:
        """Retrieve current GitHub API rate limit metrics."""
        response = self._request("GET", "/rate_limit")
        data = response.json()
        resources = data.get("resources", {})
        core = resources.get("core", {})
        return {
            "limit": core.get("limit", self.last_rate_limit or 0),
            "remaining": core.get("remaining", self.last_rate_remaining or 0),
            "reset": core.get("reset", self.last_rate_reset or 0),
            "used": core.get("used", 0),
            "raw": data,
        }

    def get_repository(self, owner: str, repo: str) -> Dict[str, Any]:
        """Inspect repository metadata via GitHub REST API."""
        path = f"/repos/{owner}/{repo}"
        response = self._request("GET", path)
        data = response.json()
        return {
            "id": data.get("id"),
            "name": data.get("name"),
            "full_name": data.get("full_name"),
            "owner": (data.get("owner") or {}).get("login", owner),
            "private": data.get("private", False),
            "default_branch": data.get("default_branch", "main"),
            "clone_url": data.get("clone_url"),
            "html_url": data.get("html_url"),
            "archived": data.get("archived", False),
            "open_issues_count": data.get("open_issues_count", 0),
            "permissions": data.get("permissions", {}),
        }

    def get_pull_request(self, owner: str, repo: str, pull_number: int) -> Dict[str, Any]:
        """Fetch details of a single pull request."""
        path = f"/repos/{owner}/{repo}/pulls/{pull_number}"
        response = self._request("GET", path)
        data = response.json()
        base = data.get("base", {})
        head = data.get("head", {})
        user = data.get("user", {})

        return {
            "number": data.get("number", pull_number),
            "title": data.get("title", ""),
            "state": data.get("state", "open"),
            "body": data.get("body", ""),
            "created_at": data.get("created_at"),
            "updated_at": data.get("updated_at"),
            "author": user.get("login", ""),
            "base_ref": base.get("ref", ""),
            "base_sha": base.get("sha", ""),
            "head_ref": head.get("ref", ""),
            "head_sha": head.get("sha", ""),
            "mergeable": data.get("mergeable"),
            "merged": bool(data.get("merged", False)),
            "merged_at": data.get("merged_at"),
            "draft": data.get("draft", False),
            "html_url": data.get("html_url", ""),
        }

    def list_pull_requests(
        self,
        owner: str,
        repo: str,
        state: str = "open",
        per_page: int = 30,
        page: int = 1,
    ) -> List[Dict[str, Any]]:
        """List pull requests for a repository."""
        path = f"/repos/{owner}/{repo}/pulls"
        params = {"state": state, "per_page": min(per_page, 100), "page": page}
        response = self._request("GET", path, params=params)
        raw_list = response.json()
        if not isinstance(raw_list, list):
            return []

        results = []
        for pr in raw_list:
            base = pr.get("base", {})
            head = pr.get("head", {})
            user = pr.get("user", {})
            results.append({
                "number": pr.get("number"),
                "title": pr.get("title"),
                "state": pr.get("state"),
                "author": user.get("login"),
                "base_ref": base.get("ref"),
                "base_sha": base.get("sha"),
                "head_ref": head.get("ref"),
                "head_sha": head.get("sha"),
                "draft": pr.get("draft", False),
                "created_at": pr.get("created_at"),
                "updated_at": pr.get("updated_at"),
                "html_url": pr.get("html_url"),
            })
        return results

    def get_commit(self, owner: str, repo: str, ref: str) -> Dict[str, Any]:
        """Fetch details of a commit by SHA or ref."""
        path = f"/repos/{owner}/{repo}/commits/{ref}"
        response = self._request("GET", path)
        data = response.json()
        commit_info = data.get("commit", {})
        author_info = commit_info.get("author", {})

        return {
            "sha": data.get("sha", ref),
            "message": commit_info.get("message", ""),
            "author_name": author_info.get("name", ""),
            "author_date": author_info.get("date", ""),
            "html_url": data.get("html_url", ""),
            "parents": [p.get("sha") for p in data.get("parents", []) if p.get("sha")],
        }

    def list_issue_comments(
        self,
        owner: str,
        repo: str,
        issue_number: int,
        per_page: int = 100,
        page: int = 1,
    ) -> List[Dict[str, Any]]:
        """List comments on a pull request or issue."""
        path = f"/repos/{owner}/{repo}/issues/{issue_number}/comments"
        params = {"per_page": min(per_page, 100), "page": page}
        response = self._request("GET", path, params=params)
        raw_list = response.json()
        if not isinstance(raw_list, list):
            return []
        return [
            {
                "id": c.get("id"),
                "body": c.get("body", ""),
                "user": (c.get("user") or {}).get("login"),
                "created_at": c.get("created_at"),
                "updated_at": c.get("updated_at"),
                "html_url": c.get("html_url"),
            }
            for c in raw_list
        ]

    def create_issue_comment(
        self,
        owner: str,
        repo: str,
        issue_number: int,
        body: str,
    ) -> Dict[str, Any]:
        """Post a new comment on a pull request or issue."""
        path = f"/repos/{owner}/{repo}/issues/{issue_number}/comments"
        response = self._request("POST", path, json_data={"body": body})
        data = response.json()
        return {
            "id": data.get("id"),
            "body": data.get("body", ""),
            "user": (data.get("user") or {}).get("login"),
            "created_at": data.get("created_at"),
            "html_url": data.get("html_url"),
        }

    def update_issue_comment(
        self,
        owner: str,
        repo: str,
        comment_id: int,
        body: str,
    ) -> Dict[str, Any]:
        """Edit an existing comment on a pull request or issue."""
        path = f"/repos/{owner}/{repo}/issues/comments/{comment_id}"
        response = self._request("PATCH", path, json_data={"body": body})
        data = response.json()
        return {
            "id": data.get("id"),
            "body": data.get("body", ""),
            "user": (data.get("user") or {}).get("login"),
            "updated_at": data.get("updated_at"),
            "html_url": data.get("html_url"),
        }

    VALID_COMMIT_STATUS_STATES = {"error", "failure", "pending", "success"}

    def create_commit_status(
        self,
        owner: str,
        repo: str,
        sha: str,
        state: str,
        description: Optional[str] = None,
        target_url: Optional[str] = None,
        context: str = "changeradar/risk-policy",
    ) -> Dict[str, Any]:
        """Publish a commit status check on a commit SHA.

        GitHub accepts strictly: 'error', 'failure', 'pending', 'success'.
        """
        clean_state = (state or "").lower().strip()
        if clean_state not in self.VALID_COMMIT_STATUS_STATES:
            raise ValueError(
                f"Invalid GitHub commit status state '{state}'. "
                f"Must be one of: {sorted(self.VALID_COMMIT_STATUS_STATES)}"
            )

        path = f"/repos/{owner}/{repo}/statuses/{sha}"
        payload: Dict[str, Any] = {
            "state": clean_state,
            "context": context,
        }
        if description:
            # GitHub description limit is 140 UTF-8 characters
            payload["description"] = description[:140]
        if target_url:
            payload["target_url"] = target_url

        response = self._request("POST", path, json_data=payload)
        data = response.json()
        return {
            "id": data.get("id"),
            "state": data.get("state", state),
            "context": data.get("context", context),
            "description": data.get("description", description),
            "target_url": data.get("target_url", target_url),
            "created_at": data.get("created_at"),
        }


def get_github_client(
    token: Optional[str] = None,
    auth_provider: Optional[GitHubAuthProvider] = None,
    transport: Optional[httpx.BaseTransport] = None,
) -> GitHubClient:
    """Factory helper to obtain a configured GitHubClient instance."""
    provider = auth_provider or resolve_auth_provider(token=token)
    return GitHubClient(auth_provider=provider, transport=transport)
