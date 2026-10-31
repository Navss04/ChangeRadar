"""Tests for repository workspace service."""

import pytest
from pathlib import Path
from app.services.repository_service import RepositoryService, RepositoryWorkspaceError


def test_get_repo_workspace_path(tmp_path):
    service = RepositoryService(storage_root=str(tmp_path))
    repo_path = service.get_repo_workspace_path("repo-uuid-123")
    assert repo_path.parent == tmp_path
    assert repo_path.name == "repo-uuid-123"


def test_reject_path_traversal(tmp_path):
    service = RepositoryService(storage_root=str(tmp_path))
    with pytest.raises(RepositoryWorkspaceError):
        service.get_repo_workspace_path("../../etc/shadow")
