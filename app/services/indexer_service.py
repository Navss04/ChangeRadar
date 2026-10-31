"""Indexing pipeline: orchestrates git clone, file scanning, AST parsing, graph building, and vector embeddings."""

import logging
import os
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.exceptions import ChangeRadarException
from app.models.code_chunk import CodeChunk
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.repository import Repository
from app.models.repository_file import RepositoryFile
from app.services import git_service, parser_service
from app.services.chunking_service import ChunkingService
from app.services.graph_service import DependencyGraph
from app.services.indexing_service import IndexingService
from app.services.repository_service import RepositoryService

logger = logging.getLogger(__name__)


def index_repository(repo_id: str, db: Session) -> bool:
    """Full indexing pipeline for a repository.

    1. Sets repo status to "indexing".
    2. Clones (or pulls) the repository.
    3. Scans Python files and records RepositoryFile rows.
    4. Walks every .py file and parses its symbols into CodeSymbol.
    5. Builds a Dependency graph and persists Dependency rows.
    6. Chunks code symbols and generates vector embeddings into CodeChunk rows.
    7. Sets repo status to "indexed".

    Returns True on success. On failure sets status to "failed" and re-raises.
    """
    repo: Repository | None = db.query(Repository).filter(Repository.id == repo_id).first()
    if repo is None:
        raise ChangeRadarException(f"Repository '{repo_id}' not found")

    try:
        # ---- Step 1: mark as indexing -------------------------------------
        repo.status = "indexing"
        db.commit()

        # ---- Step 2: clone / pull -----------------------------------------
        repo_service = RepositoryService()
        if not repo.local_path:
            repo.local_path = str(repo_service.get_repo_workspace_path(repo.id))

        workspace_info = repo_service.clone_or_update(repo.url, repo.branch, repo.id)
        current_sha = workspace_info.get("commit_sha")

        # Idempotency check: if already indexed at this commit, skip redundant re-indexing
        if repo.commit_sha and repo.commit_sha == current_sha and repo.status == "indexed":
            logger.info("Repository %s already indexed at commit %s. Skipping duplicate.", repo_id, current_sha)
            return True

        repo.commit_sha = current_sha
        if workspace_info.get("branch"):
            repo.branch = workspace_info["branch"]

        # ---- Step 3: scan files and record RepositoryFile rows -------------
        scanner = IndexingService()
        scanned_files = scanner.scan_files(repo.local_path)
        logger.info("Indexing %d Python files for repo %s", len(scanned_files), repo_id)

        # Clean previous file and symbol records
        db.query(RepositoryFile).filter(RepositoryFile.repository_id == repo_id).delete(synchronize_session=False)

        old_symbols = db.query(CodeSymbol.id).filter(CodeSymbol.repository_id == repo_id).all()
        old_symbol_ids = [s[0] for s in old_symbols]
        if old_symbol_ids:
            db.query(CodeChunk).filter(CodeChunk.symbol_id.in_(old_symbol_ids)).delete(synchronize_session=False)

        db.query(Dependency).filter(Dependency.repository_id == repo_id).delete(synchronize_session=False)
        db.query(CodeSymbol).filter(CodeSymbol.repository_id == repo_id).delete(synchronize_session=False)
        db.flush()

        if not scanned_files:
            logger.warning("Repository %s contains no Python source files.", repo_id)
            repo.status = "indexed"
            repo.updated_at = datetime.utcnow()
            db.commit()
            return True

        # Save RepositoryFile rows
        for sf in scanned_files:
            db.add(
                RepositoryFile(
                    repository_id=repo_id,
                    file_path=sf.relative_path,
                    language=sf.language,
                    commit_sha=sf.commit_sha or current_sha,
                    content_hash=sf.content_hash,
                    size_bytes=sf.size_bytes,
                )
            )
        db.flush()

        # ---- Step 4 & 5: parse symbols and persist ------------------------
        symbol_map: dict[tuple[str, str], str] = {}
        file_symbols: dict[str, list[parser_service.ParsedSymbol]] = {}
        created_symbols: list[CodeSymbol] = []

        for sf in scanned_files:
            abs_path = sf.absolute_path
            rel_path = sf.relative_path
            parsed = parser_service.parse_python_file(abs_path)
            file_symbols[abs_path] = parsed

            for sym in parsed:
                cs = CodeSymbol(
                    repository_id=repo_id,
                    file_path=rel_path,
                    symbol_name=sym.name,
                    symbol_type=sym.symbol_type,
                    start_line=sym.start_line,
                    end_line=sym.end_line,
                    signature=sym.signature,
                    docstring=sym.docstring,
                    source_code=sym.source_code,
                )
                db.add(cs)
                db.flush()
                symbol_map[(rel_path, sym.name)] = cs.id
                created_symbols.append(cs)

        # ---- Step 6: build dependency graph -------------------------------
        graph = DependencyGraph()
        for sym_id in symbol_map.values():
            graph.add_symbol(sym_id, {})

        for abs_path, parsed in file_symbols.items():
            rel_path = os.path.relpath(abs_path, repo.local_path).replace("\\", "/")
            for sym in parsed:
                if sym.symbol_type not in ("function", "method"):
                    continue
                caller_id = symbol_map.get((rel_path, sym.name))
                if caller_id is None:
                    continue

                calls = parser_service.extract_function_calls(abs_path, sym.name)
                for called_name in calls:
                    callee_id: str | None = None
                    for (_, sname), sid in symbol_map.items():
                        if sname == called_name:
                            callee_id = sid
                            break

                    if callee_id and callee_id != caller_id:
                        graph.add_dependency(caller_id, callee_id, "calls")
                        dep = Dependency(
                            repository_id=repo_id,
                            caller_id=caller_id,
                            callee_id=callee_id,
                            dependency_type="calls",
                        )
                        db.add(dep)

        # ---- Step 7: Chunking & Vector Embeddings -------------------------
        logger.info("Generating semantic embeddings for %d code symbols", len(created_symbols))
        chunker = ChunkingService()
        for cs in created_symbols:
            chunks = chunker.chunk_symbol(cs)
            for ch in chunks:
                code_chunk = CodeChunk(
                    symbol_id=cs.id,
                    chunk_text=ch.chunk_text,
                    chunk_index=ch.chunk_index,
                    embedding=ch.embedding,
                )
                db.add(code_chunk)

        # ---- Step 8: finalize ---------------------------------------------
        repo.status = "indexed"
        repo.updated_at = datetime.utcnow()
        db.commit()
        logger.info("Repository %s indexed with files, symbols, graph and embeddings successfully", repo_id)
        return True

    except Exception as exc:
        logger.exception("Indexing failed for repo %s: %s", repo_id, exc)
        try:
            repo.status = "failed"
            repo.updated_at = datetime.utcnow()
            db.commit()
        except Exception:
            db.rollback()
        raise
