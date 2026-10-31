class ChangeRadarException(Exception):
    """Base exception for all ChangeRadar errors."""

    def __init__(self, message: str = "An unexpected error occurred"):
        self.message = message
        super().__init__(self.message)


class RepositoryNotFoundError(ChangeRadarException):
    """Raised when a repository cannot be found."""

    def __init__(self, repository_id: str):
        self.repository_id = repository_id
        super().__init__(f"Repository '{repository_id}' not found")


class AnalysisError(ChangeRadarException):
    """Raised when an analysis job encounters an error."""

    def __init__(self, job_id: str, reason: str):
        self.job_id = job_id
        self.reason = reason
        super().__init__(f"Analysis job '{job_id}' failed: {reason}")
