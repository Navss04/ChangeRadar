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
    supported_source: list[str] = []
    non_code: list[str] = []

    from app.services.treesitter_service import is_supported_language

    def categorize_path(p: str):
        if p.endswith(".py"):
            all_python.append(p)
        else:
            non_python.append(p)

        if is_supported_language(p):
            supported_source.append(p)
        else:
            non_code.append(p)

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
            categorize_path(new_path)

        elif status_code.startswith("M") and len(parts) >= 2:
            path = parts[1].replace("\\", "/")
            modified.append(path)
            categorize_path(path)

        elif status_code.startswith("A") and len(parts) >= 2:
            path = parts[1].replace("\\", "/")
            added.append(path)
            categorize_path(path)

        elif status_code.startswith("D") and len(parts) >= 2:
            path = parts[1].replace("\\", "/")
            deleted.append(path)
            categorize_path(path)

        elif len(parts) >= 2:
            # Fallback for copy (C) or other statuses
            path = parts[-1].replace("\\", "/")
            modified.append(path)
            categorize_path(path)

    return {
        "modified": modified,
        "added": added,
        "deleted": deleted,
        "renamed": renamed,
        "all_python_files": list(dict.fromkeys(all_python)),
        "non_python_files": list(dict.fromkeys(non_python)),
        "supported_source_files": list(dict.fromkeys(supported_source)),
        "non_code_files": list(dict.fromkeys(non_code)),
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


# --- Phase 19.2: Pull Request Git Ref Fetching ---


def fetch_pr_head(
    local_path: str,
    pr_number: int,
    remote_name: str = "origin",
) -> str:
    """Fetch the pull request head reference into the existing local repository clone.

    Refspec: +refs/pull/{pr_number}/head:refs/remotes/{remote_name}/pr/{pr_number}

    Returns:
        str: 40-character commit SHA of the fetched PR head.

    Raises:
        ValueError: If pr_number is not a positive integer.
        ChangeRadarException: If the git fetch fails or ref is unavailable.
    """
    if not isinstance(pr_number, int) or pr_number <= 0:
        raise ValueError(f"PR number must be a positive integer, got: {pr_number}")

    if not os.path.exists(local_path):
        raise ChangeRadarException(f"Local repository path does not exist: {local_path}")

    try:
        repo = git.Repo(local_path)
    except Exception as exc:
        raise ChangeRadarException(f"Invalid git repository at '{local_path}': {exc}") from exc

    # Check if remote exists
    remotes = {r.name: r for r in repo.remotes}
    if remote_name not in remotes:
        # If origin does not exist (e.g. standalone test repo), check if pr ref exists locally
        local_ref = f"refs/remotes/{remote_name}/pr/{pr_number}"
        try:
            return repo.commit(local_ref).hexsha
        except Exception:
            raise ChangeRadarException(
                f"Remote '{remote_name}' not configured on repository '{local_path}' and local ref '{local_ref}' not found."
            )

    refspec = f"+refs/pull/{pr_number}/head:refs/remotes/{remote_name}/pr/{pr_number}"
    target_ref = f"refs/remotes/{remote_name}/pr/{pr_number}"

    # For local directory remotes (used in offline testing and local fixtures),
    # link object database via git alternates to avoid spawning msys sh.exe transport wrappers.
    remote = remotes.get(remote_name)
    if remote and os.path.exists(remote.url):
        try:
            upstream_repo = git.Repo(remote.url)
            upstream_ref = f"refs/pull/{pr_number}/head"
            upstream_commit = upstream_repo.commit(upstream_ref)

            upstream_objects = os.path.join(upstream_repo.git_dir, "objects").replace("\\", "/")
            alternates_file = os.path.join(repo.git_dir, "objects", "info", "alternates")
            os.makedirs(os.path.dirname(alternates_file), exist_ok=True)
            existing_alternates = open(alternates_file, "r", encoding="utf-8").read() if os.path.exists(alternates_file) else ""
            if upstream_objects not in existing_alternates:
                with open(alternates_file, "a", encoding="utf-8", newline="\n") as f:
                    f.write(f"{upstream_objects}\n")

            repo.git.update_ref(target_ref, upstream_commit.hexsha)
            logger.info("Synchronized PR #%d head ref from local upstream: %s", pr_number, upstream_commit.hexsha)
            return upstream_commit.hexsha
        except (git.exc.BadName, IndexError) as exc:
            raise ChangeRadarException(
                f"Pull request #{pr_number} reference not found on remote '{remote_name}'."
            ) from exc
        except Exception as exc:
            raise ChangeRadarException(
                f"Unexpected error resolving PR #{pr_number} from local remote: {exc}"
            ) from exc

    try:
        logger.info("Fetching PR ref '%s' from remote '%s' for %s", refspec, remote_name, local_path)
        repo.git.fetch(remote_name, refspec)
        commit_sha = repo.commit(target_ref).hexsha
        logger.info("Successfully fetched PR #%d head: %s", pr_number, commit_sha)
        return commit_sha
    except git.exc.GitCommandError as exc:
        err_msg = str(exc).lower()
        if "couldn't find remote ref" in err_msg or "fatal: couldn't find remote ref" in err_msg:
            raise ChangeRadarException(
                f"Pull request #{pr_number} reference not found on remote '{remote_name}'."
            ) from exc
        raise ChangeRadarException(
            f"Git fetch failed for PR #{pr_number} from '{remote_name}': {exc}"
        ) from exc
    except Exception as exc:
        raise ChangeRadarException(
            f"Unexpected error fetching PR #{pr_number}: {exc}"
        ) from exc


def ensure_pr_commits(
    local_path: str,
    pr_number: int,
    base_sha: str | None = None,
    head_sha: str | None = None,
    remote_name: str = "origin",
) -> tuple[str, str]:
    """Ensure base and head commits for a PR exist locally, fetching head ref if required.

    Returns:
        tuple[str, str]: (resolved_base_sha, resolved_head_sha)
    """
    if not isinstance(pr_number, int) or pr_number <= 0:
        raise ValueError(f"PR number must be a positive integer, got: {pr_number}")

    repo = git.Repo(local_path)

    # 1. Resolve head SHA (fetch if missing)
    resolved_head: str | None = None
    if head_sha:
        try:
            resolved_head = repo.commit(head_sha).hexsha
        except Exception:
            resolved_head = None

    if not resolved_head:
        resolved_head = fetch_pr_head(local_path, pr_number, remote_name=remote_name)

    # 2. Resolve base SHA
    resolved_base: str | None = None
    if base_sha:
        try:
            resolved_base = repo.commit(base_sha).hexsha
        except Exception:
            resolved_base = None

    if not resolved_base:
        # Fall back to base commit parent of head or default branch commit
        try:
            # First parent of PR head is often the merge base or previous commit
            resolved_base = repo.commit(f"{resolved_head}~1").hexsha
        except Exception:
            resolved_base = repo.head.commit.hexsha

    return (resolved_base, resolved_head)
