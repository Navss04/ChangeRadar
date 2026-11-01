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


def validate_commit_ref(local_path: str, ref: str) -> str:
    """Validate that ref exists in local_path repository and return full 40-character SHA."""
    return get_commit_hash(local_path, ref)


def get_commit_file_changes(
    local_path: str, base_commit: str, head_commit: str
) -> dict:
    """Extract classified file changes between two commits using git diff --name-status -M.

    Detects modified, added, deleted, and renamed files.
    Distinguishes Python files from non-Python files.
    """
    try:
        repo = git.Repo(local_path)
        # -M enables rename detection
        diff_output: str = repo.git.diff("--name-status", "-M", base_commit, head_commit)
    except git.exc.GitCommandError as exc:
        raise ChangeRadarException(
            f"Git diff failed between '{base_commit}' and '{head_commit}': {exc}"
        ) from exc
    except Exception as exc:
        raise ChangeRadarException(
            f"Unexpected error computing file changes: {exc}"
        ) from exc

    modified: list[str] = []
    added: list[str] = []
    deleted: list[str] = []
    renamed: list[dict] = []
    all_python: list[str] = []
    non_python: list[str] = []

    for raw_line in diff_output.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        parts = line.split("\t")
        if not parts:
            continue

        status_code = parts[0]

        if status_code.startswith("R") and len(parts) >= 3:
            old_path = parts[1].replace("\\", "/")
            new_path = parts[2].replace("\\", "/")
            similarity = status_code[1:]
            renamed.append({
                "old_path": old_path,
                "new_path": new_path,
                "similarity": similarity,
            })
            if new_path.endswith(".py"):
                all_python.append(new_path)
            else:
                non_python.append(new_path)

        elif status_code.startswith("M") and len(parts) >= 2:
            path = parts[1].replace("\\", "/")
            modified.append(path)
            if path.endswith(".py"):
                all_python.append(path)
            else:
                non_python.append(path)

        elif status_code.startswith("A") and len(parts) >= 2:
            path = parts[1].replace("\\", "/")
            added.append(path)
            if path.endswith(".py"):
                all_python.append(path)
            else:
                non_python.append(path)

        elif status_code.startswith("D") and len(parts) >= 2:
            path = parts[1].replace("\\", "/")
            deleted.append(path)
            if path.endswith(".py"):
                all_python.append(path)
            else:
                non_python.append(path)

        elif len(parts) >= 2:
            # Fallback for copy (C) or other statuses
            path = parts[-1].replace("\\", "/")
            modified.append(path)
            if path.endswith(".py"):
                all_python.append(path)
            else:
                non_python.append(path)

    return {
        "modified": modified,
        "added": added,
        "deleted": deleted,
        "renamed": renamed,
        "all_python_files": list(dict.fromkeys(all_python)),
        "non_python_files": list(dict.fromkeys(non_python)),
    }


def get_file_content_at_commit(
    local_path: str, commit_ref: str, file_path: str
) -> str | None:
    """Retrieve raw file content at a specific commit using git show."""
    try:
        repo = git.Repo(local_path)
        norm_path = file_path.replace("\\", "/")
        return repo.git.show(f"{commit_ref}:{norm_path}")
    except Exception as exc:
        logger.debug("Could not read %s at %s: %s", file_path, commit_ref, exc)
        return None
