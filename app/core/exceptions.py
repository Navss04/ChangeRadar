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
