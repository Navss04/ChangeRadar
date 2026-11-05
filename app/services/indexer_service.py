"""Indexing pipeline: orchestrates git clone, file scanning, AST parsing, graph building, and vector embeddings."""

import logging
import os
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.exceptions import ChangeRadarException
from app.database import SessionLocal
from app.models.analysis_job import AnalysisJob
from app.models.code_chunk import CodeChunk
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.feedback import Feedback
from app.models.impact_finding import ImpactFinding
from app.models.repository import Repository
from app.models.repository_file import RepositoryFile
from app.models.test_result import TestResult
from app.services import git_service, parser_service
from app.services.chunking_service import ChunkingService
from app.services.graph_service import DependencyGraph
from app.services.indexing_service import IndexingService
from app.services.repository_service import RepositoryService

logger = logging.getLogger(__name__)


def index_repository(repo_id: str, db: Session | None = None) -> bool:
    """Full indexing pipeline for a repository.

    Creates its own database session so it is safe to run in a BackgroundTask
    (the request's db session is closed before the background task runs).

    1. Sets repo status to "indexing".
    2. Clones (or pulls) the repository.
    3. Scans Python files and records RepositoryFile rows.
    4. Walks every .py file and parses its symbols into CodeSymbol.
    5. Builds a Dependency graph and persists Dependency rows.
    6. Chunks code symbols and generates vector embeddings into CodeChunk rows.
    7. Sets repo status to "indexed".

    Returns True on success. On failure sets status to "failed" and re-raises.
    """
    # Always open a fresh session owned by this function
    _own_session = db is None
    if _own_session:
        db = SessionLocal()

    try:
        return _run_indexing(repo_id, db)
    finally:
        if _own_session:
            db.close()


def _run_indexing(repo_id: str, db: Session) -> bool:
    """Internal indexing logic using the provided database session."""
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
        if repo.commit_sha and repo.commit_sha == current_sha and repo.status == "indexed" and repo.files_count > 0:
            logger.info("Repository %s already indexed at commit %s. Skipping duplicate.", repo_id, current_sha)
            repo.last_indexed_at = datetime.utcnow()
            repo.updated_at = datetime.utcnow()
            db.commit()
            return True

        repo.commit_sha = current_sha
        if workspace_info.get("branch"):
            repo.branch = workspace_info["branch"]

        # ---- Step 3: scan files and record RepositoryFile rows -------------
        scanner = IndexingService()
        scanned_files = scanner.scan_files(repo.local_path)
        logger.info("Indexing %d Python files for repo %s", len(scanned_files), repo_id)

        # Clean previous file and symbol records in FK-safe dependency order
        job_ids = [j[0] for j in db.query(AnalysisJob.id).filter(AnalysisJob.repository_id == repo_id).all()]
        if job_ids:
            finding_ids = [f[0] for f in db.query(ImpactFinding.id).filter(ImpactFinding.job_id.in_(job_ids)).all()]
            if finding_ids:
                for chunk in [finding_ids[i:i + 500] for i in range(0, len(finding_ids), 500)]:
                    db.query(Feedback).filter(Feedback.finding_id.in_(chunk)).delete(synchronize_session=False)
            for chunk in [job_ids[i:i + 500] for i in range(0, len(job_ids), 500)]:
                db.query(ImpactFinding).filter(ImpactFinding.job_id.in_(chunk)).delete(synchronize_session=False)
                db.query(TestResult).filter(TestResult.job_id.in_(chunk)).delete(synchronize_session=False)

        db.query(TestResult).filter(TestResult.repository_id == repo_id).delete(synchronize_session=False)
        db.query(Dependency).filter(Dependency.repository_id == repo_id).delete(synchronize_session=False)
        db.query(RepositoryFile).filter(RepositoryFile.repository_id == repo_id).delete(synchronize_session=False)

        old_symbols = db.query(CodeSymbol.id).filter(CodeSymbol.repository_id == repo_id).all()
        old_symbol_ids = [s[0] for s in old_symbols]
        if old_symbol_ids:
            for chunk in [old_symbol_ids[i:i + 500] for i in range(0, len(old_symbol_ids), 500)]:
                db.query(ImpactFinding).filter(ImpactFinding.affected_symbol_id.in_(chunk)).delete(synchronize_session=False)
                db.query(CodeChunk).filter(CodeChunk.symbol_id.in_(chunk)).delete(synchronize_session=False)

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
        name_to_ids: dict[str, list[str]] = {}
        skipped_files: list[dict[str, str]] = []

        for sf in scanned_files:
            abs_path = sf.absolute_path
            rel_path = sf.relative_path
            try:
                parsed = parser_service.parse_python_file(abs_path)
                file_symbols[abs_path] = parsed

                for sym in parsed:
                    sym_id = str(uuid.uuid4())
                    cs = CodeSymbol(
                        id=sym_id,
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
                    symbol_map[(rel_path, sym.name)] = sym_id
                    name_to_ids.setdefault(sym.name, []).append(sym_id)
                    created_symbols.append(cs)
            except Exception as file_exc:
                logger.warning("Skipping file %s due to parse failure: %s", rel_path, file_exc)
                skipped_files.append({"file_path": rel_path, "reason": str(file_exc)})

        if skipped_files:
            logger.info("Repository %s: skipped %d files due to parse errors", repo_id, len(skipped_files))
        db.flush()

        # ---- Step 6: build dependency graph -------------------------------
        graph = DependencyGraph()
        for sym_id in symbol_map.values():
            graph.add_symbol(sym_id, {"is_recursive": False})

        repo_seen_edges: set[tuple[str, str]] = set()

        for abs_path, parsed in file_symbols.items():
            try:
                rel_path = os.path.relpath(abs_path, repo.local_path).replace("\\", "/")
                file_dir = os.path.dirname(rel_path).replace("\\", "/")
                try:
                    with open(abs_path, "r", encoding="utf-8", errors="replace") as fh:
                        f_content = fh.read()
                    file_analysis = parser_service.extract_imports_and_calls(f_content, filename=abs_path)
                    calls_by_sym = file_analysis["calls_by_symbol"]
                    imports = file_analysis["imports"]
                except Exception:
                    calls_by_sym = parser_service.extract_all_calls_in_file(abs_path)
                    imports = {}

                for sym in parsed:
                    if sym.symbol_type not in ("function", "method"):
                        continue
                    sym_key = f"{sym.parent_class}.{sym.name}" if sym.parent_class else sym.name
                    caller_id = symbol_map.get((rel_path, sym.name)) or symbol_map.get((rel_path, sym_key))
                    if caller_id is None:
                        continue

                    calls_data = calls_by_sym.get(sym_key) or calls_by_sym.get(sym.name, [])
                    called_names = [c["target"] if isinstance(c, dict) else c for c in calls_data]

                    for raw_called in called_names:
                        if "." in raw_called:
                            parts = raw_called.split(".")
                            receiver = parts[0]
                            called_name = parts[-1]
                            import_info = imports.get(receiver)
                        else:
                            called_name = raw_called
                            import_info = imports.get(called_name)

                        callee_id = None
                        confidence = "confirmed"

                        # 1. Local symbol in the same file
                        local_id = symbol_map.get((rel_path, called_name))
                        if local_id == caller_id:
                            # Recursive self-call detected
                            graph.graph.nodes[caller_id]["is_recursive"] = True
                            continue

                        if local_id:
                            callee_id = local_id
                            confidence = "confirmed"

                        # 2. Match via import (handles relative & absolute imports)
                        elif import_info:
                            level = import_info.get("level", 0)
                            mod_name = import_info.get("module", "")

                            if level > 0:
                                # Relative import (e.g., from .models or from ..core)
                                dir_parts = [p for p in file_dir.split("/") if p]
                                target_parts = dir_parts[:max(0, len(dir_parts) - (level - 1))]
                                if mod_name:
                                    target_parts.extend(mod_name.split("."))
                                resolved_prefix = "/".join(target_parts)
                            else:
                                resolved_prefix = mod_name.replace(".", "/")

                            for (f_p, s_n), c_id in symbol_map.items():
                                f_p_norm = f_p.replace("\\", "/").rstrip(".py")
                                if (resolved_prefix in f_p_norm or f_p_norm.endswith(resolved_prefix)) and (s_n == called_name or s_n == import_info["name"]):
                                    if c_id == caller_id:
                                        graph.graph.nodes[caller_id]["is_recursive"] = True
                                    else:
                                        callee_id = c_id
                                        confidence = "confirmed"
                                    break

                        # 3. Fallback to candidate list (inferred / heuristic)
                        if not callee_id:
                            candidates = name_to_ids.get(called_name)
                            if candidates:
                                for cand in candidates:
                                    if cand == caller_id:
                                        graph.graph.nodes[caller_id]["is_recursive"] = True
                                    else:
                                        callee_id = cand
                                        confidence = "inferred"
                                        break

                        if callee_id and (caller_id, callee_id) not in repo_seen_edges:
                            repo_seen_edges.add((caller_id, callee_id))
                            graph.add_dependency(caller_id, callee_id, "calls", confidence=confidence)
                            dep = Dependency(
                                id=str(uuid.uuid4()),
                                repository_id=repo_id,
                                caller_id=caller_id,
                                callee_id=callee_id,
                                dependency_type="calls",
                            )
                            db.add(dep)
            except Exception as dep_err:
                logger.warning("Error computing dependencies for %s: %s", abs_path, dep_err)
        db.flush()

        # ---- Step 7: Chunking & Vector Embeddings -------------------------
        logger.info("Generating semantic embeddings for %d code symbols", len(created_symbols))
        chunker = ChunkingService()
        for cs in created_symbols:
            chunks = chunker.chunk_symbol(cs)
            for ch in chunks:
                code_chunk = CodeChunk(
                    id=str(uuid.uuid4()),
                    symbol_id=cs.id,
                    chunk_text=ch.chunk_text,
                    chunk_index=ch.chunk_index,
                    embedding=ch.embedding,
                )
                db.add(code_chunk)
        db.flush()

        # ---- Step 8: finalize ---------------------------------------------
        if not repo.owner:
            try:
                from app.services.github_service import parse_repo_info
                info = parse_repo_info(repo.url)
                repo.owner = info.get("owner")
            except Exception:
                pass

        repo.files_count = len(scanned_files)
        repo.functions_count = sum(1 for sym in created_symbols if sym.symbol_type in ("function", "method"))
        repo.classes_count = sum(1 for sym in created_symbols if sym.symbol_type == "class")
        repo.dependencies_count = db.query(Dependency).filter(Dependency.repository_id == repo_id).count()
        repo.last_indexed_at = datetime.utcnow()
        repo.status = "indexed"
        repo.updated_at = datetime.utcnow()
        db.commit()
        logger.info(
            "Repository %s indexed with %d files, %d functions, %d classes, %d dependencies successfully",
            repo_id,
            repo.files_count,
            repo.functions_count,
            repo.classes_count,
            repo.dependencies_count,
        )
        return True

    except Exception as exc:
        logger.exception("Indexing failed for repo %s: %s", repo_id, exc)
        try:
            db.rollback()
            fail_repo = db.query(Repository).filter(Repository.id == repo_id).first()
            if fail_repo:
                fail_repo.status = "failed"
                fail_repo.updated_at = datetime.utcnow()
                db.commit()
        except Exception:
            db.rollback()
        raise
