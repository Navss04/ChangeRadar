"""Indexing pipeline: orchestrates git clone, file scanning, AST parsing, graph building, and vector embeddings."""

import json
import logging
import os
import re
from typing import Any, Optional
import uuid
from datetime import datetime

from sqlalchemy import or_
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
from app.services.chunking_service import ChunkSpec, ChunkingService
from app.services.embedding_service import (
    BaseEmbeddingProvider,
    EmbeddingModelUnavailableError,
    get_embedding_provider,
)
from app.services.graph_service import DependencyGraph
from app.services.indexing_service import IndexingService
from app.services.repository_service import RepositoryService
from app.services.vector_store import ChromaVectorStore, VectorChunkRecord

PYTHON_STDLIB_MODULES = {
    "os", "sys", "re", "math", "json", "time", "datetime", "logging", "random",
    "hashlib", "subprocess", "shutil", "tempfile", "pathlib", "collections",
    "itertools", "functools", "typing", "io", "copy", "uuid", "socket", "urllib",
    "http", "traceback", "threading", "multiprocessing", "asyncio", "unittest",
    "pytest", "contextlib", "inspect", "csv", "sqlite3", "pickle", "base64",
    "dataclasses", "abc", "enum", "warnings", "weakref", "gc", "platform",
    "struct", "signal", "glob", "fnmatch", "errno", "ctypes", "zipfile", "tarfile",
}

PYTHON_BUILTINS = {
    "print", "len", "range", "str", "int", "float", "bool", "list", "dict", "set",
    "tuple", "type", "isinstance", "issubclass", "getattr", "setattr", "hasattr",
    "delattr", "open", "super", "enumerate", "zip", "map", "filter", "min", "max",
    "sum", "abs", "round", "any", "all", "id", "hash", "repr", "iter", "next",
    "sorted", "reversed", "dir", "vars", "callable", "bytes", "bytearray",
}

logger = logging.getLogger(__name__)


def load_tsconfig_paths(repo_root: str) -> dict:
    """Load and parse tsconfig.json or jsconfig.json path mappings safely."""
    for config_name in ("tsconfig.json", "jsconfig.json"):
        cfg_path = os.path.join(repo_root, config_name)
        if os.path.isfile(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
                content = re.sub(r"//.*$", "", content, flags=re.MULTILINE)
                content = re.sub(r"/\*.*?\*/", "", content, flags=re.DOTALL)
                content = re.sub(r",\s*([\}\]])", r"\1", content)
                data = json.loads(content)
                compiler_options = data.get("compilerOptions", {})
                base_url = compiler_options.get("baseUrl", ".").strip("./").strip("/")
                paths = compiler_options.get("paths", {})
                return {
                    "base_url": base_url,
                    "paths": paths,
                    "config_path": cfg_path,
                }
            except Exception as exc:
                logger.warning("Failed to parse %s: %s", cfg_path, exc)
    return {"base_url": ".", "paths": {}}


def resolve_ts_import_path(mod_name: str, file_dir: str, tsconfig_config: dict) -> list[str]:
    """Generate candidate repository-relative file paths for a TS/JS import."""
    candidates: list[str] = []
    norm_mod = mod_name.replace("\\", "/").strip()

    if norm_mod.startswith("./") or norm_mod.startswith("../"):
        norm = os.path.normpath(os.path.join(file_dir, norm_mod)).replace("\\", "/").lstrip("/")
        candidates.extend([
            norm,
            f"{norm}.ts",
            f"{norm}.tsx",
            f"{norm}.mts",
            f"{norm}.cts",
            f"{norm}.js",
            f"{norm}.jsx",
            f"{norm}.mjs",
            f"{norm}.cjs",
            f"{norm}/index.ts",
            f"{norm}/index.tsx",
            f"{norm}/index.js",
            f"{norm}/index.jsx",
        ])
        return candidates

    paths = tsconfig_config.get("paths", {})
    base_url = tsconfig_config.get("base_url", "").strip("./").strip("/")
    matched_alias = False

    for pattern, targets in paths.items():
        if pattern.endswith("/*"):
            prefix = pattern[:-2]
            if norm_mod.startswith(prefix):
                matched_alias = True
                suffix = norm_mod[len(prefix):]
                for target in targets:
                    target_prefix = target[:-2] if target.endswith("/*") else target
                    comb = f"{target_prefix}{suffix}".strip("./").strip("/")
                    if base_url and not comb.startswith(base_url):
                        comb = f"{base_url}/{comb}".strip("/")
                    clean = os.path.normpath(comb).replace("\\", "/").lstrip("/")
                    candidates.extend([
                        clean,
                        f"{clean}.ts",
                        f"{clean}.tsx",
                        f"{clean}.js",
                        f"{clean}.jsx",
                        f"{clean}/index.ts",
                        f"{clean}/index.tsx",
                        f"{clean}/index.js",
                        f"{clean}/index.jsx",
                    ])
        elif pattern == norm_mod:
            matched_alias = True
            for target in targets:
                comb = target.strip("./").strip("/")
                if base_url and not comb.startswith(base_url):
                    comb = f"{base_url}/{comb}".strip("/")
                clean = os.path.normpath(comb).replace("\\", "/").lstrip("/")
                candidates.extend([
                    clean,
                    f"{clean}.ts",
                    f"{clean}.tsx",
                    f"{clean}.js",
                    f"{clean}.jsx",
                    f"{clean}/index.ts",
                    f"{clean}/index.tsx",
                ])

    if not matched_alias and base_url:
        comb = f"{base_url}/{norm_mod}".strip("/")
        clean = os.path.normpath(comb).replace("\\", "/").lstrip("/")
        candidates.extend([
            clean,
            f"{clean}.ts",
            f"{clean}.tsx",
            f"{clean}.js",
            f"{clean}.jsx",
            f"{clean}/index.ts",
            f"{clean}/index.tsx",
            f"{clean}/index.js",
            f"{clean}/index.jsx",
        ])

    return candidates


def resolve_barrel_reexport(
    file_path: str,
    target_name: str,
    file_reexports: dict[str, list[dict[str, Any]]],
    symbol_map: dict[tuple[str, str], str],
    tsconfig_paths: dict[str, Any],
    visited: set[str],
) -> Optional[str]:
    """Recursively trace barrel re-exports to find the defining symbol ID."""
    norm_path = file_path.replace("\\", "/").lstrip("/")
    if norm_path in visited:
        return None
    visited.add(norm_path)

    reexports = file_reexports.get(norm_path, [])
    file_dir = os.path.dirname(norm_path).replace("\\", "/")

    for rx in reexports:
        rx_type = rx.get("type")
        source = rx.get("source", "")
        if not source:
            continue

        cand_targets = resolve_ts_import_path(source, file_dir, tsconfig_paths)

        if rx_type == "all":
            # export * from './foo'
            for cand in cand_targets:
                sym_id = symbol_map.get((cand, target_name))
                if sym_id:
                    return sym_id
                sub_sym = resolve_barrel_reexport(cand, target_name, file_reexports, symbol_map, tsconfig_paths, visited)
                if sub_sym:
                    return sub_sym
        elif rx_type == "named":
            # export { foo as bar } from './foo'
            export_name = rx.get("export_name", rx.get("name"))
            if export_name == target_name:
                orig_name = rx.get("name", target_name)
                for cand in cand_targets:
                    sym_id = symbol_map.get((cand, orig_name))
                    if sym_id:
                        return sym_id
                    sub_sym = resolve_barrel_reexport(cand, orig_name, file_reexports, symbol_map, tsconfig_paths, visited)
                    if sub_sym:
                        return sub_sym

    return None


def index_repository(
    repo_id: str,
    db: Session | None = None,
    skip_embeddings: bool = False,
) -> bool:
    """Full indexing pipeline for a repository.

    Creates its own database session so it is safe to run in a BackgroundTask
    (the request's db session is closed before the background task runs).

    1. Sets repo status to "indexing".
    2. Clones (or pulls) the repository.
    3. Scans Python files and records RepositoryFile rows.
    4. Walks every .py file and parses its symbols into CodeSymbol.
    5. Builds a Dependency graph and persists Dependency rows.
    6. Chunks code symbols and generates vector embeddings into CodeChunk rows (optional).
    7. Sets repo status to "indexed".

    Returns True on success. On failure sets status to "failed" and re-raises.
    """
    # Always open a fresh session owned by this function
    _own_session = db is None
    if _own_session:
        db = SessionLocal()

    try:
        return _run_indexing(repo_id, db, skip_embeddings=skip_embeddings)
    finally:
        if _own_session:
            db.close()


def _run_indexing(repo_id: str, db: Session, skip_embeddings: bool = False) -> bool:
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
        # Snapshot existing embeddings by (file_path, symbol_name, chunk_index, content_hash, embedding_model)
        # so unchanged chunks are reused incrementally across reindexing runs.
        cached_embeddings: dict[tuple[str, str, int, str, str], list[float]] = {}
        if old_symbol_ids:
            for chunk in [old_symbol_ids[i:i + 500] for i in range(0, len(old_symbol_ids), 500)]:
                existing_chunks = db.query(CodeChunk).filter(CodeChunk.symbol_id.in_(chunk)).all()
                for ec in existing_chunks:
                    if ec.file_path and ec.symbol_name and ec.content_hash and ec.embedding_model and isinstance(ec.embedding, list):
                        cached_embeddings[(ec.file_path, ec.symbol_name, ec.chunk_index, ec.content_hash, ec.embedding_model)] = ec.embedding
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
        path_to_lang: dict[str, str] = {sf.absolute_path: sf.language for sf in scanned_files}

        for sf in scanned_files:
            abs_path = sf.absolute_path
            rel_path = sf.relative_path
            try:
                if sf.language == "python":
                    parsed = parser_service.parse_python_file(abs_path)
                else:
                    from app.services import treesitter_service
                    parsed = treesitter_service.parse_source_file(abs_path, language=sf.language)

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
                    if sym.symbol_type != "import":
                        symbol_map[(rel_path, sym.name)] = sym_id
                        if sym.parent_class:
                            symbol_map[(rel_path, f"{sym.parent_class}.{sym.name}")] = sym_id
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

        # Load tsconfig / jsconfig path mappings if available
        tsconfig_paths = load_tsconfig_paths(repo.local_path)

        # Pre-pass: extract imports, calls, re-exports, class heritage, and packages across all files
        file_calls_map: dict[str, dict[str, Any]] = {}
        file_imports_map: dict[str, dict[str, Any]] = {}
        file_reexports_map: dict[str, list[dict[str, Any]]] = {}
        file_heritage_map: dict[str, dict[str, Any]] = {}
        file_package_map: dict[str, str] = {}
        dir_files_map: dict[str, list[str]] = {}
        pkg_files_map: dict[str, list[str]] = {}

        for abs_path in file_symbols.keys():
            rel_p = os.path.relpath(abs_path, repo.local_path).replace("\\", "/")
            f_dir = os.path.dirname(rel_p).replace("\\", "/")
            dir_files_map.setdefault(f_dir, []).append(rel_p)
            fl = path_to_lang.get(abs_path, "python")
            try:
                with open(abs_path, "r", encoding="utf-8", errors="replace") as fh:
                    fc = fh.read()
                if fl == "python":
                    analysis = parser_service.extract_imports_and_calls(fc, filename=abs_path)
                else:
                    from app.services import treesitter_service
                    analysis = treesitter_service.extract_imports_and_calls(fc, file_path=abs_path, language=fl)
            except Exception:
                analysis = {"calls_by_symbol": {}, "imports": {}, "reexports": [], "heritage": {}, "package_name": None}

            file_calls_map[rel_p] = analysis.get("calls_by_symbol", {})
            file_imports_map[rel_p] = analysis.get("imports", {})
            file_reexports_map[rel_p] = analysis.get("reexports", [])
            file_heritage_map[rel_p] = analysis.get("heritage", {})
            pkg_name = analysis.get("package_name")
            if pkg_name:
                file_package_map[rel_p] = pkg_name
                pkg_files_map.setdefault(pkg_name, []).append(rel_p)

        # Add class heritage dependencies (inherits / implements)
        for rel_p, heritage_dict in file_heritage_map.items():
            f_dir = os.path.dirname(rel_p).replace("\\", "/")
            f_imports = file_imports_map.get(rel_p, {})
            for cls_name, h_info in heritage_dict.items():
                cls_id = symbol_map.get((rel_p, cls_name))
                if not cls_id:
                    continue

                targets_to_resolve = []
                base_cls = h_info.get("extends")
                if base_cls:
                    targets_to_resolve.append((base_cls, "inherits"))
                for iface in h_info.get("implements", []):
                    targets_to_resolve.append((iface, "inherits"))

                for target_name, dep_type in targets_to_resolve:
                    target_id = None
                    # 1. Local in same file
                    target_id = symbol_map.get((rel_p, target_name))

                    # 2. Match via imports
                    if not target_id and target_name in f_imports:
                        imp = f_imports[target_name]
                        mod = imp.get("module", "") if isinstance(imp, dict) else ""
                        orig_name = imp.get("name", target_name) if isinstance(imp, dict) else target_name
                        if mod:
                            cands = resolve_ts_import_path(mod, f_dir, tsconfig_paths)
                            for c in cands:
                                tid = symbol_map.get((c, orig_name)) or symbol_map.get((c, target_name))
                                if tid:
                                    target_id = tid
                                    break
                                barrel_tid = resolve_barrel_reexport(
                                    c, orig_name, file_reexports_map, symbol_map, tsconfig_paths, set()
                                )
                                if barrel_tid:
                                    target_id = barrel_tid
                                    break

                    # 3. Match via same package (Java / Go)
                    if not target_id and rel_p in file_package_map:
                        cur_pkg = file_package_map[rel_p]
                        for sib_p in pkg_files_map.get(cur_pkg, []):
                            if sib_p == rel_p:
                                continue
                            tid = symbol_map.get((sib_p, target_name))
                            if tid:
                                target_id = tid
                                break

                    # 4. Fallback candidate
                    if not target_id:
                        cand_ids = name_to_ids.get(target_name, [])
                        if cand_ids:
                            target_id = cand_ids[0]

                    if target_id and (cls_id, target_id) not in repo_seen_edges:
                        repo_seen_edges.add((cls_id, target_id))
                        graph.add_dependency(cls_id, target_id, dep_type, confidence="confirmed")
                        dep = Dependency(
                            id=str(uuid.uuid4()),
                            repository_id=repo_id,
                            caller_id=cls_id,
                            callee_id=target_id,
                            dependency_type=dep_type,
                        )
                        db.add(dep)

        for abs_path, parsed in file_symbols.items():
            try:
                rel_path = os.path.relpath(abs_path, repo.local_path).replace("\\", "/")
                file_dir = os.path.dirname(rel_path).replace("\\", "/")
                f_lang = path_to_lang.get(abs_path, "python")
                is_js_ts = f_lang in ("typescript", "javascript", "tsx") or any(
                    rel_path.endswith(ext) for ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
                )

                calls_by_sym = file_calls_map.get(rel_path, {})
                imports = file_imports_map.get(rel_path, {})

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
                            import_info = imports.get(receiver) or imports.get(called_name)
                        else:
                            receiver = None
                            called_name = raw_called
                            import_info = imports.get(called_name)

                        callee_id = None
                        confidence = "confirmed"

                        # 1. Local symbol in the same file
                        local_id = symbol_map.get((rel_path, called_name))
                        if not local_id and sym.parent_class:
                            local_id = symbol_map.get((rel_path, f"{sym.parent_class}.{called_name}"))

                        if local_id == caller_id:
                            # Recursive self-call detected
                            graph.graph.nodes[caller_id]["is_recursive"] = True
                            continue

                        if local_id:
                            callee_id = local_id
                            confidence = "confirmed"

                        # 2. Same-package directory resolution (Go and Java)
                        if not callee_id:
                            is_go = f_lang == "go" or rel_path.endswith(".go")
                            is_java = f_lang == "java" or rel_path.endswith(".java")

                            if is_go:
                                cur_pkg = file_package_map.get(rel_path)
                                for sib_p in dir_files_map.get(file_dir, []):
                                    if sib_p == rel_path:
                                        continue
                                    sib_pkg = file_package_map.get(sib_p)
                                    if not cur_pkg or not sib_pkg or sib_pkg == cur_pkg or sib_pkg.startswith(cur_pkg):
                                        # Receiver method call (e.g. s.Run() where sym.parent_class is Server)
                                        if sym.parent_class:
                                            cand_id = symbol_map.get((sib_p, f"{sym.parent_class}.{called_name}"))
                                            if cand_id:
                                                callee_id = cand_id
                                                confidence = "confirmed"
                                                break
                                        if receiver:
                                            cand_id = symbol_map.get((sib_p, f"{receiver}.{called_name}"))
                                            if cand_id:
                                                callee_id = cand_id
                                                confidence = "confirmed"
                                                break
                                        # Unqualified package function (e.g. Add(a, b))
                                        cand_id = symbol_map.get((sib_p, called_name))
                                        if cand_id:
                                            callee_id = cand_id
                                            confidence = "confirmed"
                                            break

                            elif is_java:
                                cur_pkg = file_package_map.get(rel_path)
                                if cur_pkg and cur_pkg in pkg_files_map:
                                    for sib_p in pkg_files_map[cur_pkg]:
                                        if sib_p == rel_path:
                                            continue
                                        lookups = [called_name]
                                        if receiver:
                                            lookups.append(f"{receiver}.{called_name}")
                                            lookups.append(receiver)
                                        for lk in lookups:
                                            cand_id = symbol_map.get((sib_p, lk))
                                            if cand_id:
                                                callee_id = cand_id
                                                confidence = "confirmed"
                                                break
                                        if callee_id:
                                            break

                        # 3. Inherited method in the same class hierarchy
                        if not callee_id and sym.parent_class and (is_js_ts or (f_lang == "java" or rel_path.endswith(".java"))):
                            cls_heritage = file_heritage_map.get(rel_path, {}).get(sym.parent_class, {})
                            parent_cls = cls_heritage.get("extends")
                            if parent_cls:
                                # Check same file
                                parent_method_id = symbol_map.get((rel_path, f"{parent_cls}.{called_name}"))
                                if parent_method_id:
                                    callee_id = parent_method_id
                                    confidence = "confirmed"
                                else:
                                    # Check imported parent class
                                    p_imp = imports.get(parent_cls)
                                    if p_imp and isinstance(p_imp, dict):
                                        p_mod = p_imp.get("module", "")
                                        if p_mod and is_js_ts:
                                            cands = resolve_ts_import_path(p_mod, file_dir, tsconfig_paths)
                                            for cand in cands:
                                                pm_id = symbol_map.get((cand, f"{parent_cls}.{called_name}")) or symbol_map.get((cand, called_name))
                                                if pm_id:
                                                    callee_id = pm_id
                                                    confidence = "confirmed"
                                                    break
                                    elif (f_lang == "java" or rel_path.endswith(".java")):
                                        cur_pkg = file_package_map.get(rel_path)
                                        if cur_pkg and cur_pkg in pkg_files_map:
                                            for sib_p in pkg_files_map[cur_pkg]:
                                                pm_id = symbol_map.get((sib_p, f"{parent_cls}.{called_name}")) or symbol_map.get((sib_p, called_name))
                                                if pm_id:
                                                    callee_id = pm_id
                                                    confidence = "confirmed"
                                                    break

                        # 4. Match via import
                        if not callee_id and import_info:
                            target_sym_name = (
                                import_info.get("name", called_name)
                                if isinstance(import_info, dict) and import_info.get("name")
                                else called_name
                            )
                            mod_name = import_info.get("module", "") if isinstance(import_info, dict) else ""

                            if is_js_ts and mod_name:
                                candidates = resolve_ts_import_path(mod_name, file_dir, tsconfig_paths)
                                for cand in candidates:
                                    cand_id = symbol_map.get((cand, target_sym_name))
                                    if not cand_id and receiver and receiver != target_sym_name:
                                        cand_id = symbol_map.get((cand, f"{receiver}.{target_sym_name}")) or symbol_map.get((cand, target_sym_name))
                                    if cand_id:
                                        if cand_id == caller_id:
                                            graph.graph.nodes[caller_id]["is_recursive"] = True
                                        else:
                                            callee_id = cand_id
                                            confidence = "confirmed"
                                        break

                                    # Barrel re-export resolution
                                    barrel_id = resolve_barrel_reexport(
                                        cand, target_sym_name, file_reexports_map, symbol_map, tsconfig_paths, set()
                                    )
                                    if barrel_id:
                                        if barrel_id == caller_id:
                                            graph.graph.nodes[caller_id]["is_recursive"] = True
                                        else:
                                            callee_id = barrel_id
                                            confidence = "confirmed"
                                        break
                            elif (f_lang == "java" or rel_path.endswith(".java")) and mod_name:
                                norm_pkg = mod_name.replace(".", "/")
                                for (f_p, s_n), c_id in symbol_map.items():
                                    f_p_norm = os.path.splitext(f_p.replace("\\", "/"))[0]
                                    if (norm_pkg in f_p_norm or f_p_norm.endswith(norm_pkg)) and (
                                        s_n == target_sym_name or (receiver and s_n == f"{receiver}.{target_sym_name}") or s_n == receiver
                                    ):
                                        if c_id == caller_id:
                                            graph.graph.nodes[caller_id]["is_recursive"] = True
                                        else:
                                            callee_id = c_id
                                            confidence = "confirmed"
                                        break
                            else:
                                level = import_info.get("level", 0) if isinstance(import_info, dict) else 0
                                if mod_name.startswith("./") or mod_name.startswith("../"):
                                    norm_mod = os.path.normpath(os.path.join(file_dir, mod_name)).replace("\\", "/")
                                    resolved_prefix = norm_mod.lstrip("/")
                                elif level > 0:
                                    dir_parts = [p for p in file_dir.split("/") if p]
                                    target_parts = dir_parts[:max(0, len(dir_parts) - (level - 1))]
                                    if mod_name:
                                        target_parts.extend(mod_name.split("."))
                                    resolved_prefix = "/".join(target_parts)
                                else:
                                    resolved_prefix = mod_name.replace(".", "/")

                                for (f_p, s_n), c_id in symbol_map.items():
                                    f_p_norm = os.path.splitext(f_p.replace("\\", "/"))[0]
                                    if (not resolved_prefix or resolved_prefix in f_p_norm or f_p_norm.endswith(resolved_prefix)) and (
                                        s_n == called_name or (isinstance(import_info, dict) and s_n == import_info.get("name"))
                                    ):
                                        if c_id == caller_id:
                                            graph.graph.nodes[caller_id]["is_recursive"] = True
                                        else:
                                            callee_id = c_id
                                            confidence = "confirmed"
                                        break

                        # 4b. Java Wildcard Imports: import foo.bar.*
                        if not callee_id and (f_lang == "java" or rel_path.endswith(".java")) and "*" in imports:
                            wildcards = imports["*"]
                            if isinstance(wildcards, list):
                                for wc in wildcards:
                                    wc_pkg = wc.get("module", "")
                                    if wc_pkg and wc_pkg in pkg_files_map:
                                        for f_in_pkg in pkg_files_map[wc_pkg]:
                                            target_lookups = [called_name]
                                            if receiver:
                                                target_lookups.append(f"{receiver}.{called_name}")
                                                target_lookups.append(receiver)
                                            for t_lookup in target_lookups:
                                                cand_id = symbol_map.get((f_in_pkg, t_lookup))
                                                if cand_id:
                                                    callee_id = cand_id
                                                    confidence = "confirmed"
                                                    break
                                            if callee_id:
                                                break
                                    if callee_id:
                                        break

                        # 5. Fallback to candidate list (inferred / heuristic)
                        if not callee_id:
                            is_py = f_lang == "python" or rel_path.endswith(".py")
                            is_phantom_candidate = False
                            if is_py:
                                if receiver and receiver in PYTHON_STDLIB_MODULES:
                                    is_phantom_candidate = True
                                elif not receiver and called_name in PYTHON_BUILTINS:
                                    is_phantom_candidate = True

                            if not is_phantom_candidate:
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

        # ---- Step 7: Incremental Chunking & Persistent Vector Embeddings -----
        if not skip_embeddings:
            logger.info("Indexing semantic chunks for %d code symbols", len(created_symbols))
            try:
                index_symbol_chunks(
                    repo_id=repo_id,
                    commit_hash=current_sha or "HEAD",
                    symbols=created_symbols,
                    db=db,
                    cached_embeddings=cached_embeddings,
                )
            except EmbeddingModelUnavailableError as emb_err:
                logger.error(
                    "Semantic embedding model unavailable during repository indexing for %s: %s. "
                    "AST and dependency graph remain indexed; semantic vectors were not generated.",
                    repo_id,
                    emb_err,
                )
            db.flush()
        else:
            logger.info("Skipping semantic vector chunking (skip_embeddings=True, deterministic CI mode).")

        # ---- Step 8: finalize ---------------------------------------------
        if not repo.owner:
            try:
                from app.services.github_service import parse_repo_info
                info = parse_repo_info(repo.url)
                repo.owner = info.get("owner")
            except Exception:
                pass

        if scanned_files:
            from collections import Counter
            lang_counts = Counter(sf.language for sf in scanned_files if sf.language and sf.language != "unknown")
            if lang_counts:
                repo.language = lang_counts.most_common(1)[0][0]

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


def index_symbol_chunks(
    repo_id: str,
    commit_hash: str,
    symbols: list[CodeSymbol],
    db: Session,
    cached_embeddings: dict[tuple[str, str, int, str, str], list[float]] | None = None,
    embedding_provider: BaseEmbeddingProvider | None = None,
    vector_store: ChromaVectorStore | None = None,
) -> dict[str, int]:
    """Incrementally chunk symbols, reuse unchanged embeddings, and persist to SQLite + ChromaDB."""
    provider = embedding_provider or get_embedding_provider()
    store = vector_store or ChromaVectorStore()
    chunker = ChunkingService(embedding_provider=provider)
    model_id = provider.model_identifier
    expected_dim = provider.dimension
    cache = cached_embeddings or {}

    all_specs: list[tuple[CodeSymbol, ChunkSpec]] = []
    for cs in symbols:
        for spec in chunker.build_chunk_specs(cs):
            all_specs.append((cs, spec))

    reused_count = 0
    to_embed_indices: list[int] = []
    embeddings_by_idx: dict[int, list[float]] = {}

    for idx, (_cs, spec) in enumerate(all_specs):
        key = (spec.file_path, spec.symbol_name, spec.chunk_index, spec.content_hash, model_id)
        cached_vec = cache.get(key)
        if cached_vec is not None and len(cached_vec) == expected_dim:
            embeddings_by_idx[idx] = cached_vec
            reused_count += 1
        else:
            to_embed_indices.append(idx)

    embedded_count = 0
    if to_embed_indices:
        texts = [all_specs[i][1].chunk_text for i in to_embed_indices]
        new_vecs = provider.embed_batch(texts)
        for i, vec in zip(to_embed_indices, new_vecs):
            embeddings_by_idx[i] = vec
        embedded_count = len(new_vecs)

    # Replace repository vectors in ChromaDB to remove deleted/stale chunks cleanly
    store.delete_repository(repo_id)

    vector_records: list[VectorChunkRecord] = []
    for idx, (cs, spec) in enumerate(all_specs):
        vec = embeddings_by_idx[idx]
        dim = len(vec)
        det_chunk_id = f"{repo_id}:{commit_hash}:{cs.id}:{spec.chunk_index}"

        code_chunk = CodeChunk(
            id=str(uuid.uuid4()),
            repository_id=repo_id,
            symbol_id=cs.id,
            commit_hash=commit_hash,
            file_path=spec.file_path,
            symbol_name=spec.symbol_name,
            symbol_type=spec.symbol_type,
            start_line=spec.start_line,
            end_line=spec.end_line,
            chunk_text=spec.chunk_text,
            chunk_index=spec.chunk_index,
            content_hash=spec.content_hash,
            embedding_model=model_id,
            embedding_dim=dim,
            embedding=vec,
        )
        db.add(code_chunk)

        vector_records.append(
            VectorChunkRecord(
                chunk_id=det_chunk_id,
                repository_id=repo_id,
                symbol_id=cs.id,
                commit_hash=commit_hash,
                file_path=spec.file_path,
                symbol_name=spec.symbol_name,
                symbol_type=spec.symbol_type,
                start_line=spec.start_line,
                end_line=spec.end_line,
                chunk_index=spec.chunk_index,
                content_hash=spec.content_hash,
                embedding_model=model_id,
                embedding_dim=dim,
                chunk_text=spec.chunk_text,
                embedding=vec,
            )
        )

    store.upsert_chunks(vector_records)
    return {
        "total_chunks": len(all_specs),
        "reused_embeddings": reused_count,
        "generated_embeddings": embedded_count,
    }


def delete_symbols_safely(
    symbol_ids: list[str],
    db: Session,
    vector_store: ChromaVectorStore | None = None,
) -> int:
    """Delete CodeSymbol rows and all dependent child records in FK-safe order.

    Order: Feedback -> ImpactFinding -> Dependency -> CodeChunk (+ ChromaDB) -> CodeSymbol.
    Preserves all unrelated repository data.
    """
    if not symbol_ids:
        return 0

    deleted_count = 0
    for batch in [symbol_ids[i:i + 500] for i in range(0, len(symbol_ids), 500)]:
        finding_ids = [
            f[0]
            for f in db.query(ImpactFinding.id).filter(ImpactFinding.affected_symbol_id.in_(batch)).all()
        ]
        if finding_ids:
            for f_batch in [finding_ids[i:i + 500] for i in range(0, len(finding_ids), 500)]:
                db.query(Feedback).filter(Feedback.finding_id.in_(f_batch)).delete(synchronize_session=False)

        db.query(ImpactFinding).filter(ImpactFinding.affected_symbol_id.in_(batch)).delete(synchronize_session=False)
        db.query(Dependency).filter(
            or_(Dependency.caller_id.in_(batch), Dependency.callee_id.in_(batch))
        ).delete(synchronize_session=False)

        if vector_store is not None:
            chunks = db.query(CodeChunk).filter(CodeChunk.symbol_id.in_(batch)).all()
            chroma_ids = [
                f"{c.repository_id}:{c.commit_hash}:{c.symbol_id}:{c.chunk_index}"
                for c in chunks
                if c.repository_id and c.commit_hash
            ]
            if chroma_ids:
                vector_store.delete_by_ids(chroma_ids)

        db.query(CodeChunk).filter(CodeChunk.symbol_id.in_(batch)).delete(synchronize_session=False)
        deleted_count += db.query(CodeSymbol).filter(CodeSymbol.id.in_(batch)).delete(synchronize_session=False)

    return deleted_count


def reindex_repository_embeddings(
    repo_id: str,
    db: Session,
    embedding_provider: BaseEmbeddingProvider | None = None,
    vector_store: ChromaVectorStore | None = None,
) -> dict[str, int]:
    """Incrementally re-index semantic embeddings for an already-parsed repository."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if repo is None:
        raise ChangeRadarException(f"Repository '{repo_id}' not found")

    try:
        symbols = db.query(CodeSymbol).filter(CodeSymbol.repository_id == repo_id).all()
        existing_chunks = db.query(CodeChunk).filter(CodeChunk.repository_id == repo_id).all()
        cached_embeddings: dict[tuple[str, str, int, str, str], list[float]] = {}
        for ec in existing_chunks:
            if ec.file_path and ec.symbol_name and ec.content_hash and ec.embedding_model and isinstance(ec.embedding, list):
                cached_embeddings[(ec.file_path, ec.symbol_name, ec.chunk_index, ec.content_hash, ec.embedding_model)] = ec.embedding

        stats = index_symbol_chunks(
            repo_id=repo_id,
            commit_hash=repo.commit_sha or "HEAD",
            symbols=symbols,
            db=db,
            cached_embeddings=cached_embeddings,
            embedding_provider=embedding_provider,
            vector_store=vector_store,
        )
        db.commit()
        return stats
    except Exception:
        db.rollback()
        raise


def delete_repository_safely(repo_id: str, db: Session, vector_store: ChromaVectorStore | None = None) -> None:
    """Safely delete a repository and all its dependent child records in FK-safe order."""
    from app.models.analysis_job import AnalysisJob
    from app.models.impact_finding import ImpactFinding
    from app.models.test_result import TestResult
    from app.models.feedback import Feedback

    store = vector_store or ChromaVectorStore()
    try:
        store.delete_repository(repo_id)
    except Exception as exc:
        logger.warning("Could not delete vectors for repo %s: %s", repo_id, exc)

    job_ids = [j.id for j in db.query(AnalysisJob.id).filter(AnalysisJob.repository_id == repo_id).all()]
    if job_ids:
        db.query(Feedback).filter(Feedback.job_id.in_(job_ids)).delete(synchronize_session=False)
        db.query(ImpactFinding).filter(ImpactFinding.job_id.in_(job_ids)).delete(synchronize_session=False)
        db.query(TestResult).filter(TestResult.job_id.in_(job_ids)).delete(synchronize_session=False)
        db.query(AnalysisJob).filter(AnalysisJob.id.in_(job_ids)).delete(synchronize_session=False)

    from app.models.pull_request import PullRequest
    from app.models.pull_request_analysis import PullRequestAnalysis
    db.query(PullRequestAnalysis).filter(PullRequestAnalysis.repository_id == repo_id).delete(synchronize_session=False)
    db.query(PullRequest).filter(PullRequest.repository_id == repo_id).delete(synchronize_session=False)
    db.query(CodeChunk).filter(CodeChunk.repository_id == repo_id).delete(synchronize_session=False)
    db.query(Dependency).filter(Dependency.repository_id == repo_id).delete(synchronize_session=False)
    db.query(CodeSymbol).filter(CodeSymbol.repository_id == repo_id).delete(synchronize_session=False)
    db.query(RepositoryFile).filter(RepositoryFile.repository_id == repo_id).delete(synchronize_session=False)
    db.query(Repository).filter(Repository.id == repo_id).delete(synchronize_session=False)
    db.commit()
    logger.info("Safely deleted repository %s and all dependent records.", repo_id)
