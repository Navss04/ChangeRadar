"""GitHub and Git URL validation and inspection service."""

import ipaddress
import logging
import re
from urllib.parse import urlparse

import git

from app.core.exceptions import (
    BranchNotFoundError,
    ChangeRadarException,
    CloneError,
    InvalidRepositoryURLError,
    RemoteRepositoryNotFoundError,
)

logger = logging.getLogger(__name__)


def is_private_or_local_host(hostname: str) -> bool:
    """Check if a hostname resolves to localhost, private IP, or link-local address."""
    if not hostname:
        return True

    lower = hostname.lower()
    if lower in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        return True

    try:
        ip = ipaddress.ip_address(hostname)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        # Not a raw IP address; hostname like github.com
        return False


def validate_repo_url(url: str) -> str:
    """Validate that the URL is a safe, well-formed public git repository URL.

    Returns the sanitized, canonical URL or raises InvalidRepositoryURLError.
    """
    if not url or not isinstance(url, str):
        raise InvalidRepositoryURLError("Repository URL must be a non-empty string.")

    cleaned = url.strip()

    # Reject dangerous protocols
    parsed = urlparse(cleaned)
    if parsed.scheme and parsed.scheme not in ("http", "https"):
        raise InvalidRepositoryURLError(f"Unsupported protocol '{parsed.scheme}'. Only HTTPS is permitted.")

    # Check for localhost / SSRF targets
    if parsed.hostname and is_private_or_local_host(parsed.hostname):
        raise InvalidRepositoryURLError(f"Access to local or private address '{parsed.hostname}' is prohibited.")

    # Match standard git provider or https git URL
    if not cleaned.startswith("http://") and not cleaned.startswith("https://"):
        cleaned = f"https://{cleaned}"
        parsed = urlparse(cleaned)

    if not parsed.netloc or not parsed.path or parsed.path == "/":
        raise InvalidRepositoryURLError(f"Invalid repository URL format: '{url}'.")

    # Canonicalize and strip query strings (e.g. ?utm_source=...) and fragments (#...)
    clean_path = parsed.path.rstrip("/")
    return f"{parsed.scheme}://{parsed.netloc}{clean_path}"


def parse_repo_info(url: str) -> dict:
    """Parse owner, repo name, and clean clone URL from a repository URL."""
    validated_url = validate_repo_url(url)
    parsed = urlparse(validated_url)

    path_parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(path_parts) >= 2:
        owner = path_parts[-2]
        repo_name = path_parts[-1].removesuffix(".git")
    elif len(path_parts) == 1:
        owner = "unknown"
        repo_name = path_parts[0].removesuffix(".git")
    else:
        owner = "unknown"
        repo_name = "repository"

    return {
        "url": validated_url,
        "owner": owner,
        "name": repo_name,
        "host": parsed.netloc,
    }


def inspect_remote_repository(
    repo_url: str,
    requested_branch: str | None = None,
    fallback_to_default: bool = False,
) -> tuple[str, str]:
    """Inspect a remote or local git repository to discover branch and commit SHA.

    Returns:
        tuple[str, str]: (resolved_branch_name, commit_sha)

    Raises:
        InvalidRepositoryURLError: If the URL format is invalid.
        RemoteRepositoryNotFoundError: If the repository cannot be found or accessed.
        BranchNotFoundError: If requested_branch does not exist on the remote repository and fallback_to_default is False.
        CloneError: On unexpected git remote errors.
    """
    import os

    # Local repo fixture support for offline testing
    if os.path.isdir(repo_url):
        try:
            repo = git.Repo(repo_url)
            heads = {b.name: b.commit.hexsha for b in repo.branches}
            if requested_branch:
                if requested_branch in heads:
                    return (requested_branch, heads[requested_branch])
                if not fallback_to_default:
                    raise BranchNotFoundError(requested_branch, repo_url)
                logger.warning(
                    "Requested branch '%s' not in local branches %s. Auto-detecting active/default branch.",
                    requested_branch,
                    list(heads.keys()),
                )
            active_branch = repo.active_branch.name if not repo.head.is_detached else ("main" if "main" in heads else ("master" if "master" in heads else "main"))
            return (active_branch, repo.head.commit.hexsha)
        except BranchNotFoundError:
            raise
        except Exception as exc:
            raise RemoteRepositoryNotFoundError(repo_url) from exc

    validated_url = validate_repo_url(repo_url)
    g = git.cmd.Git()
    try:
        raw_output = g.ls_remote(validated_url)
    except git.exc.GitCommandError as exc:
        msg = str(exc).lower()
        if any(err in msg for err in ["not found", "repository not found", "could not read username", "authentication failed", "fatal: repository"]):
            raise RemoteRepositoryNotFoundError(repo_url) from exc
        raise CloneError(f"Failed to query remote repository '{repo_url}': {exc}") from exc

    heads: dict[str, str] = {}
    head_sha: str | None = None

    for line in raw_output.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            sha, ref = parts[0], parts[1]
            if ref == "HEAD":
                head_sha = sha
            elif ref.startswith("refs/heads/"):
                b_name = ref.removeprefix("refs/heads/")
                heads[b_name] = sha

    if requested_branch:
        if requested_branch in heads:
            return (requested_branch, heads[requested_branch])
        if not fallback_to_default:
            raise BranchNotFoundError(requested_branch, repo_url)
        logger.warning(
            "Requested branch '%s' not found on %s. Auto-detecting repository default branch.",
            requested_branch,
            repo_url,
        )

    if head_sha:
        for b_name, b_sha in heads.items():
            if b_sha == head_sha:
                return (b_name, head_sha)
        # Fallback to standard names if matching sha not found
        default_branch = "main" if "main" in heads else ("master" if "master" in heads else next(iter(heads.keys()), "main"))
        return (default_branch, head_sha)

    if heads:
        default_branch = "main" if "main" in heads else ("master" if "master" in heads else next(iter(heads.keys())))
        return (default_branch, heads[default_branch])

    raise RemoteRepositoryNotFoundError(repo_url)


# --- Phase 19: Centralized GitHub API & Auth Re-exports ---

from app.services.github_auth import (  # noqa: E402
    AnonymousAuthProvider,
    GitHubAppAuthProvider,
    GitHubAuthProvider,
    TokenAuthProvider,
    mask_secret,
    resolve_auth_provider,
)
from app.services.github_client import (  # noqa: E402
    GitHubClient,
    get_github_client,
)

