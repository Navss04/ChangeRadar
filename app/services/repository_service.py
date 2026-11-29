"""Repository management service: workspace sandboxing, cloning, and metadata inspection."""

import logging
import os
import shutil
import stat
from pathlib import Path
from typing import Any, Dict

import git

from app.config import settings
from app.core.exceptions import ChangeRadarException

logger = logging.getLogger(__name__)


def _safe_rmtree(target_path: Path) -> None:
    """Safely remove a directory tree, clearing Windows read-only attributes."""
    if not target_path.exists():
        return

    def _remove_readonly(func, path, _):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except Exception:
            pass

    shutil.rmtree(target_path, onerror=_remove_readonly)



class RepositoryWorkspaceError(ChangeRadarException):
    """Raised when repository workspace preparation or cloning fails."""
    pass


class RepositoryService:
    """Manages secure local repository workspaces and git cloning operations."""

    def __init__(self, storage_root: str | None = None):
        self.storage_root = Path(storage_root or settings.STORAGE_DIR).resolve()
        self.storage_root.mkdir(parents=True, exist_ok=True)

    def get_repo_workspace_path(self, repo_id: str) -> Path:
        """Resolve a safe, sandboxed local directory path for a repository ID."""
        target_path = (self.storage_root / repo_id).resolve()

        # Security check: ensure path does not escape the storage root (path traversal protection)
        try:
            target_path.relative_to(self.storage_root)
        except ValueError:
            raise RepositoryWorkspaceError(f"Security violation: path '{target_path}' escapes storage root.")

        return target_path

    def clone_or_update(self, repo_url: str, branch: str, repo_id: str) -> Dict[str, Any]:
        """Clone or update a repository into its sandboxed local workspace.

        Returns metadata:
            {
                "local_path": str,
                "commit_sha": str,
                "branch": str,
                "size_bytes": int
            }
        """
        dest_dir = self.get_repo_workspace_path(repo_id)

        try:
            if os.path.isdir(repo_url):
                # Local repository directory (e.g. test fixtures or local workspaces)
                if str(Path(repo_url).resolve()) != str(dest_dir.resolve()):
                    if not (dest_dir / ".git").is_dir():
                        shutil.copytree(repo_url, dest_dir, dirs_exist_ok=True)
                repo = git.Repo(str(dest_dir))
                commit_sha = repo.head.commit.hexsha
                active_branch = repo.active_branch.name if not repo.head.is_detached else branch
                total_size = sum(f.stat().st_size for f in dest_dir.rglob("*") if f.is_file())
                return {
                    "local_path": str(dest_dir),
                    "commit_sha": commit_sha,
                    "branch": active_branch,
                    "size_bytes": total_size,
                }

            if (dest_dir / ".git").is_dir():
                logger.info("Repository exists at %s; checking updates for branch %s", dest_dir, branch)
                repo = git.Repo(str(dest_dir))
                try:
                    origin = repo.remotes.origin
                    origin.fetch()
                    try:
                        repo.git.checkout(branch)
                        origin.pull()
                    except Exception as co_err:
                        logger.warning("Could not checkout/pull branch %s (%s). Remaining on current HEAD.", branch, co_err)
                except Exception as fetch_err:
                    logger.warning("Could not fetch remote updates for %s (%s). Proceeding with local repository workspace.", repo_url, fetch_err)
            else:
                _safe_rmtree(dest_dir)
                logger.info("Cloning %s (branch %s) to %s", repo_url, branch, dest_dir)
                try:
                    repo = git.Repo.clone_from(
                        url=repo_url,
                        to_path=str(dest_dir),
                        branch=branch,
                        depth=50,  # Shallow clone with history for diff analysis
                    )
                except git.exc.GitCommandError as exc1:
                    logger.warning("Shallow clone for %s (branch %s) failed: %s. Retrying clean clone without branch flag...", repo_url, branch, exc1)
                    _safe_rmtree(dest_dir)
                    try:
                        repo = git.Repo.clone_from(
                            url=repo_url,
                            to_path=str(dest_dir),
                            branch=branch,
                        )
                    except git.exc.GitCommandError as exc2:
                        logger.warning("Branch '%s' clone failed: %s. Falling back to default branch clone...", branch, exc2)
                        _safe_rmtree(dest_dir)
                        try:
                            repo = git.Repo.clone_from(
                                url=repo_url,
                                to_path=str(dest_dir),
                            )
                        except git.exc.GitCommandError as exc3:
                            # If remote clone fails (e.g. network timeout, rate limit, or sandbox offline mode),
                            # check if an existing workspace in storage_root has already cloned this repo URL.
                            clean_target_url = repo_url.rstrip("/")
                            if clean_target_url.endswith(".git"):
                                clean_target_url = clean_target_url[:-4]
                            found_local_source = None

                            for item in self.storage_root.iterdir():
                                if item.is_dir() and item != dest_dir and (item / ".git").is_dir():
                                    try:
                                        existing_repo = git.Repo(str(item))
                                        existing_origin = existing_repo.remotes.origin.url.rstrip("/")
                                        if existing_origin.endswith(".git"):
                                            existing_origin = existing_origin[:-4]
                                        if existing_origin.lower() == clean_target_url.lower():
                                            found_local_source = item
                                            break
                                    except Exception:
                                        continue

                            if found_local_source:
                                logger.info(
                                    "Cloning failed (%s). Found local repository cache for %s at %s. Copying workspace...",
                                    exc3,
                                    repo_url,
                                    found_local_source,
                                )
                                shutil.rmtree(dest_dir, ignore_errors=True)
                                shutil.copytree(found_local_source, dest_dir, dirs_exist_ok=True)
                                repo = git.Repo(str(dest_dir))
                            else:
                                raise

            # Retrieve commit SHA
            commit_sha = repo.head.commit.hexsha
            try:
                active_branch = repo.active_branch.name if not repo.head.is_detached else branch
            except (TypeError, Exception):
                active_branch = branch

            # Calculate disk size
            total_size = sum(f.stat().st_size for f in dest_dir.rglob("*") if f.is_file())

            if total_size > settings.MAX_REPO_SIZE_BYTES:
                raise RepositoryWorkspaceError(
                    f"Repository size ({total_size} bytes) exceeds configured limit of {settings.MAX_REPO_SIZE_BYTES} bytes."
                )

            return {
                "local_path": str(dest_dir),
                "commit_sha": commit_sha,
                "branch": active_branch,
                "size_bytes": total_size,
            }

        except git.exc.GitCommandError as exc:
            raise RepositoryWorkspaceError(f"Git execution error while cloning {repo_url}: {exc}") from exc
        except Exception as exc:
            raise RepositoryWorkspaceError(f"Failed to prepare repository workspace: {exc}") from exc

    def cleanup_workspace(self, repo_id: str) -> None:
        """Safely remove a repository's local workspace on deletion."""
        dest_dir = self.get_repo_workspace_path(repo_id)
        if dest_dir.exists():
            shutil.rmtree(dest_dir, ignore_errors=True)
            logger.info("Cleaned up workspace for repo %s", repo_id)
