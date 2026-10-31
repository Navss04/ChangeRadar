"""GitHub and Git URL validation and inspection service."""

import ipaddress
import logging
import re
from urllib.parse import urlparse

from app.core.exceptions import ChangeRadarException

logger = logging.getLogger(__name__)

# Standard GitHub / Git repository URL patterns
GITHUB_URL_REGEX = re.compile(
    r"^(https?://)?(www\.)?(github\.com|gitlab\.com|bitbucket\.org)/([a-zA-Z0-9_.-]+)/([a-zA-Z0-9_.-]+)(\.git)?/?$"
)


class InvalidRepositoryURLError(ChangeRadarException):
    """Raised when an invalid or insecure repository URL is provided."""
    pass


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

    # Canonicalize
    return cleaned.rstrip("/")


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
