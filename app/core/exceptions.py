"""Custom exception hierarchy for ChangeRadar."""


class ChangeRadarException(Exception):
    """Base exception for all ChangeRadar errors."""

    def __init__(self, message: str = "An unexpected error occurred"):
        self.message = message
        super().__init__(self.message)


class InvalidRepositoryURLError(ChangeRadarException):
    """Raised when an invalid, unsupported, or insecure repository URL is provided."""
    pass


class RemoteRepositoryNotFoundError(ChangeRadarException):
    """Raised when a remote repository does not exist on GitHub or is inaccessible."""

    def __init__(self, url: str):
        self.url = url
        super().__init__(f"Remote repository at '{url}' was not found or is private.")


class BranchNotFoundError(ChangeRadarException):
    """Raised when a specified branch does not exist on the remote repository."""

    def __init__(self, branch: str, url: str):
        self.branch = branch
        self.url = url
        super().__init__(f"Branch '{branch}' does not exist on repository '{url}'.")


class CloneError(ChangeRadarException):
    """Raised when git clone, fetch, or checkout operations fail."""
    pass


class RepositoryNotFoundError(ChangeRadarException):
    """Raised when a repository ID does not exist in the database."""

    def __init__(self, repository_id: str):
        self.repository_id = repository_id
        super().__init__(f"Repository '{repository_id}' not found")


class NoPythonFilesError(ChangeRadarException):
    """Raised or warned when a repository has no supported Python source files."""

    def __init__(self, repo_name: str):
        self.repo_name = repo_name
        super().__init__(f"Repository '{repo_name}' contains no supported Python source files.")


class AnalysisError(ChangeRadarException):
    """Raised when an analysis job encounters an unrecoverable error."""

    def __init__(self, job_id: str, reason: str):
        self.job_id = job_id
        self.reason = reason
        super().__init__(f"Analysis job '{job_id}' failed: {reason}")


# --- GitHub API & Authentication Exceptions (Phase 19) ---


class GitHubAPIError(ChangeRadarException):
    """Base exception for GitHub REST API errors."""

    def __init__(self, message: str, status_code: int | None = None, response_body: str | None = None):
        self.status_code = status_code
        self.response_body = response_body
        super().__init__(message)


class GitHubAuthenticationError(GitHubAPIError):
    """Raised when GitHub authentication fails (invalid or expired token/key)."""

    def __init__(self, message: str = "GitHub authentication failed: invalid or expired token.", status_code: int = 401, response_body: str | None = None):
        super().__init__(message, status_code=status_code, response_body=response_body)


class GitHubRateLimitExceededError(GitHubAPIError):
    """Raised when GitHub API rate limits are exceeded (HTTP 403 / 429)."""

    def __init__(
        self,
        message: str = "GitHub API rate limit exceeded.",
        reset_timestamp: int | None = None,
        retry_after: int | None = None,
        status_code: int = 403,
        response_body: str | None = None,
    ):
        self.reset_timestamp = reset_timestamp
        self.retry_after = retry_after
        super().__init__(message, status_code=status_code, response_body=response_body)


class GitHubResourceNotFoundError(GitHubAPIError):
    """Raised when a requested GitHub resource (repository, pull request, commit) is not found."""

    def __init__(self, message: str = "Requested GitHub resource not found.", status_code: int = 404, response_body: str | None = None):
        super().__init__(message, status_code=status_code, response_body=response_body)


class GitHubPermissionError(GitHubAPIError):
    """Raised when authenticated GitHub identity lacks required permission or scopes for a resource."""

    def __init__(self, message: str = "Insufficient permissions or scopes for GitHub resource.", status_code: int = 403, response_body: str | None = None):
        super().__init__(message, status_code=status_code, response_body=response_body)


# --- GitHub Webhook Exceptions (Phase 19.3) ---


class WebhookError(ChangeRadarException):
    """Base exception for webhook handling errors."""
    pass


class WebhookSignatureVerificationError(WebhookError):
    """Raised when webhook HMAC signature is missing, malformed, or invalid."""
    pass


class WebhookConfigurationError(WebhookError):
    """Raised when webhook processing is invoked but GITHUB_WEBHOOK_SECRET is unconfigured."""
    pass


class WebhookPayloadError(WebhookError):
    """Raised when webhook payload JSON is malformed or missing required fields."""
    pass
