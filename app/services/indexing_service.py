"""File scanner and repository indexing service."""

import hashlib
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Set

from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import ChangeRadarException
from app.models.repository import Repository
from app.models.repository_file import RepositoryFile
from app.services.github_service import validate_repo_url
from app.services.repository_service import RepositoryService
from app.services.treesitter_service import detect_language, is_supported_language

logger = logging.getLogger(__name__)

# Directories to strictly exclude from scanning
IGNORED_DIRS: Set[str] = {
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    ".tox",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
    "node_modules",
    "site-packages",
    ".idea",
    ".vscode",
    ".eggs",
    "target",
    "vendor",
    "bin",
    "obj",
    ".next",
    "out",
}


@dataclass
class ScannedFile:
    relative_path: str
    absolute_path: str
    language: str
    size_bytes: int
    content_hash: str
    commit_sha: str | None


class IndexingService:
    """Scans and indexes source-code files for a registered repository."""

    def __init__(self, repo_service: RepositoryService | None = None):
        self.repo_service = repo_service or RepositoryService()

    @staticmethod
    def compute_sha256(file_path: Path) -> str:
        """Calculate SHA-256 hash of a file's content."""
        hasher = hashlib.sha256()
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    def scan_files(self, local_path: str, commit_sha: str | None = None) -> List[ScannedFile]:
        """Walk repository files, skipping ignored folders and applying limits."""
        root = Path(local_path).resolve()
        scanned: List[ScannedFile] = []

        for dirpath, dirnames, filenames in os.walk(root):
            # Prune ignored directories in-place
            dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".")]

            for fname in filenames:
                if len(scanned) >= settings.MAX_REPO_FILES:
                    logger.warning("Reached maximum file scanning limit (%d files)", settings.MAX_REPO_FILES)
                    break

                lang = detect_language(fname)
                if not lang:
                    continue

                abs_fpath = Path(dirpath) / fname
                try:
                    stat = abs_fpath.stat()
                    if stat.st_size > settings.MAX_FILE_SIZE_BYTES:
                        logger.warning("Skipping oversized file: %s (%d bytes)", abs_fpath, stat.st_size)
                        continue

                    rel_path = abs_fpath.relative_to(root).as_posix()
                    content_hash = self.compute_sha256(abs_fpath)

                    scanned.append(
                        ScannedFile(
                            relative_path=rel_path,
                            absolute_path=str(abs_fpath),
                            language=lang,
                            size_bytes=stat.st_size,
                            content_hash=content_hash,
                            commit_sha=commit_sha,
                        )
                    )
                except Exception as exc:
                    logger.warning("Could not scan file %s: %s", abs_fpath, exc)

        logger.info("Scanned %d source files in %s", len(scanned), local_path)
        return scanned

    def execute_ingestion(self, repo_id: str, db: Session) -> Dict[str, Any]:
        """Clone/update repository, scan its files, and store records in repository_files."""
        repo = db.query(Repository).filter(Repository.id == repo_id).first()
        if not repo:
            raise ChangeRadarException(f"Repository '{repo_id}' not found.")

        try:
            # 1. Update status to indexing
            repo.status = "indexing"
            db.commit()

            # 2. Validate URL
            validated_url = validate_repo_url(repo.url)

            # 3. Clone or update into local workspace
            meta = self.repo_service.clone_or_update(
                repo_url=validated_url,
                branch=repo.branch or "main",
                repo_id=repo.id,
            )

            local_path = meta["local_path"]
            commit_sha = meta["commit_sha"]
            repo.local_path = local_path
            repo.branch = meta["branch"]

            # 4. Scan files
            files = self.scan_files(local_path=local_path, commit_sha=commit_sha)

            # 5. Clear previous file records if re-indexing
            db.query(RepositoryFile).filter(RepositoryFile.repository_id == repo.id).delete()
            db.flush()

            # 6. Insert repository_files
            for f in files:
                db.add(
                    RepositoryFile(
                        repository_id=repo.id,
                        file_path=f.relative_path,
                        language=f.language,
                        commit_sha=f.commit_sha,
                        content_hash=f.content_hash,
                        size_bytes=f.size_bytes,
                    )
                )

            # 7. Complete indexing
            repo.status = "indexed"
            repo.updated_at = datetime.utcnow()
            db.commit()

            logger.info("Successfully ingested and indexed repo %s: %d files at commit %s", repo.name, len(files), commit_sha)
            return {
                "repo_id": repo.id,
                "name": repo.name,
                "branch": repo.branch,
                "commit_sha": commit_sha,
                "files_scanned": len(files),
                "status": "indexed",
            }

        except Exception as exc:
            logger.exception("Repository ingestion failed for %s: %s", repo_id, exc)
            try:
                repo.status = "failed"
                repo.updated_at = datetime.utcnow()
                db.commit()
            except Exception:
                db.rollback()
            raise
