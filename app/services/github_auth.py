"""Secure GitHub Authentication Providers for ChangeRadar (Phase 19).

Supports Token-based Authentication (PAT / fine-grained tokens) and provides an
extensible interface for GitHub App installation authentication. All credentials
are kept strictly on the backend and masked in representations.
"""

from abc import ABC, abstractmethod
import logging
from typing import Optional

from app.config import settings

logger = logging.getLogger(__name__)


def mask_secret(secret: Optional[str], visible_prefix: int = 4, visible_suffix: int = 4) -> str:
    """Mask a secret string for safe logging and status output."""
    if not secret:
        return "<none>"
    s = secret.strip()
    if len(s) <= visible_prefix + visible_suffix:
        return "********"
    prefix = s[:visible_prefix]
    suffix = s[-visible_suffix:]
    return f"{prefix}****{suffix}"


class GitHubAuthProvider(ABC):
    """Abstract base class for GitHub authentication strategies."""

    @abstractmethod
    def get_auth_headers(self) -> dict[str, str]:
        """Return HTTP headers required for authentication."""
        pass

    @abstractmethod
    def get_auth_type(self) -> str:
        """Return the name/type of authentication strategy."""
        pass

    @abstractmethod
    def is_authenticated(self) -> bool:
        """Return True if credentials are provided."""
        pass

    @abstractmethod
    def get_masked_identifier(self) -> str:
        """Return a masked representation of the credential for safe inspection."""
        pass


class AnonymousAuthProvider(GitHubAuthProvider):
    """Unauthenticated provider for querying public GitHub endpoints within rate limits (60/hr)."""

    def get_auth_headers(self) -> dict[str, str]:
        return {}

    def get_auth_type(self) -> str:
        return "anonymous"

    def is_authenticated(self) -> bool:
        return False

    def get_masked_identifier(self) -> str:
        return "anonymous"

    def __repr__(self) -> str:
        return "<AnonymousAuthProvider>"


class TokenAuthProvider(GitHubAuthProvider):
    """Token-based authentication using Personal Access Tokens (PAT) or fine-grained tokens."""

    def __init__(self, token: str):
        cleaned = token.strip() if token else ""
        if not cleaned:
            raise ValueError("GitHub token must be a non-empty string.")
        self._token = cleaned

    def get_auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def get_auth_type(self) -> str:
        return "token"

    def is_authenticated(self) -> bool:
        return True

    def get_masked_identifier(self) -> str:
        return mask_secret(self._token)

    def __repr__(self) -> str:
        return f"<TokenAuthProvider token={self.get_masked_identifier()}>"


class GitHubAppAuthProvider(GitHubAuthProvider):
    """GitHub App authentication strategy using App ID, Private Key, and Installation ID.

    Designed for future GitHub App webhook integration (Phase 19.3+).
    """

    def __init__(
        self,
        app_id: str,
        private_key: str,
        installation_id: Optional[str] = None,
    ):
        if not app_id or not private_key:
            raise ValueError("GitHub App authentication requires app_id and private_key.")
        self.app_id = app_id.strip()
        self._private_key = private_key.strip()
        self.installation_id = installation_id.strip() if installation_id else None
        self._installation_token: Optional[str] = None

    def get_auth_headers(self) -> dict[str, str]:
        # If an installation token is active, use Bearer token
        if self._installation_token:
            return {"Authorization": f"Bearer {self._installation_token}"}
        # Placeholder for JWT generation (when GitHub App token minting is active)
        return {"Authorization": f"Bearer {self._installation_token or ''}"}

    def get_auth_type(self) -> str:
        return "github_app"

    def is_authenticated(self) -> bool:
        return bool(self.app_id and self._private_key)

    def get_masked_identifier(self) -> str:
        return f"app_id={self.app_id}, installation={self.installation_id or 'none'}"

    def set_installation_token(self, token: str) -> None:
        """Set cached installation token obtained via App JWT."""
        self._installation_token = token.strip() if token else None

    def __repr__(self) -> str:
        return f"<GitHubAppAuthProvider {self.get_masked_identifier()}>"


def resolve_auth_provider(
    token: Optional[str] = None,
    app_id: Optional[str] = None,
    private_key: Optional[str] = None,
    installation_id: Optional[str] = None,
) -> GitHubAuthProvider:
    """Resolve the appropriate GitHubAuthProvider from explicit parameters or app settings."""
    # 1. Explicit token
    if token and token.strip():
        return TokenAuthProvider(token.strip())

    # 2. Configured settings GITHUB_TOKEN
    if settings.GITHUB_TOKEN and settings.GITHUB_TOKEN.strip():
        return TokenAuthProvider(settings.GITHUB_TOKEN.strip())

    # 3. Explicit or configured GitHub App credentials
    resolved_app_id = app_id or settings.GITHUB_APP_ID
    resolved_key = private_key or settings.GITHUB_APP_PRIVATE_KEY
    resolved_inst = installation_id or settings.GITHUB_APP_INSTALLATION_ID

    if resolved_app_id and resolved_key:
        return GitHubAppAuthProvider(
            app_id=resolved_app_id,
            private_key=resolved_key,
            installation_id=resolved_inst,
        )

    # 4. Fallback to unauthenticated anonymous provider
    return AnonymousAuthProvider()
