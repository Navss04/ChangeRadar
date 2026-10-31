"""Git integration service for cloning repos and inspecting file changes."""

import logging
import os
from pathlib import Path

import git

from app.core.exceptions import ChangeRadarException

logger = logging.getLogger(__name__)


def clone_repository(url: str, local_path: str) -> bool:
    """Clone a git repository to local_path.

    If the directory already exists and is a valid repo, performs a git pull
    instead.  Returns True on success, raises ChangeRadarException on failure.
    """
    try:
        if os.path.exists(local_path):
            repo = git.Repo(local_path)
            origin = repo.remotes.origin
            origin.pull()
            logger.info("Pulled latest changes for repo at %s", local_path)
        else:
            git.Repo.clone_from(url, local_path)
            logger.info("Cloned %s to %s", url, local_path)
        return True
    except git.exc.GitCommandError as exc:
        raise ChangeRadarException(
            f"Git command error cloning/pulling {url}: {exc}"
        ) from exc
    except Exception as exc:
        raise ChangeRadarException(
            f"Unexpected error cloning repository {url}: {exc}"
        ) from exc


def get_changed_files(local_path: str, base_commit: str, head_commit: str) -> list[str]:
    """Return list of .py file paths changed between two commits.

    Paths are relative to the repository root.
    """
    try:
        repo = git.Repo(local_path)
        diff_output: str = repo.git.diff("--name-only", base_commit, head_commit)
        all_changed = [line.strip() for line in diff_output.splitlines() if line.strip()]
        python_files = [f for f in all_changed if f.endswith(".py")]
        logger.info(
            "Found %d changed .py files between %s..%s",
            len(python_files),
            base_commit,
            head_commit,
        )
        return python_files
    except git.exc.GitCommandError as exc:
        raise ChangeRadarException(
            f"Git diff failed ({base_commit}..{head_commit}): {exc}"
        ) from exc
    except Exception as exc:
        raise ChangeRadarException(
            f"Unexpected error computing changed files: {exc}"
        ) from exc


def get_all_python_files(local_path: str) -> list[str]:
    """Walk the directory tree and return absolute paths of all .py files."""
    py_files: list[str] = []
    for root, dirs, files in os.walk(local_path):
        # Skip hidden directories (e.g. .git)
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fname in files:
            if fname.endswith(".py"):
                py_files.append(str(Path(root) / fname))
    logger.debug("Found %d Python files in %s", len(py_files), local_path)
    return py_files


def get_commit_hash(local_path: str, ref: str = "HEAD") -> str:
    """Return the full commit hash for a git ref."""
    try:
        repo = git.Repo(local_path)
        return repo.commit(ref).hexsha
    except git.exc.BadName as exc:
        raise ChangeRadarException(f"Bad git ref '{ref}': {exc}") from exc
    except Exception as exc:
        raise ChangeRadarException(
            f"Unexpected error resolving ref '{ref}': {exc}"
        ) from exc
