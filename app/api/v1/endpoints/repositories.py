from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.repository import Repository
from app.models.repository_file import RepositoryFile
from app.schemas.repository import RepositoryCreate, RepositoryList, RepositoryResponse
from app.services import indexer_service
from app.services.github_service import parse_repo_info, validate_repo_url

router = APIRouter()


def derive_repo_name(url: str) -> str:
    """Extract repository name from GitHub or Git URL."""
    try:
        info = parse_repo_info(url)
        return info["name"]
    except Exception:
        clean_url = url.strip().rstrip("/")
        if clean_url.endswith(".git"):
            clean_url = clean_url[:-4]
        name = clean_url.split("/")[-1]
        return name if name else "repository"


@router.post("", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED)
def create_repository(body: RepositoryCreate, db: Session = Depends(get_db)):
    """Register a new repository with GitHub URL and branch, avoiding duplicate records."""
    from datetime import datetime
    from sqlalchemy import func

    validated_url = validate_repo_url(body.url)
    info = parse_repo_info(validated_url)
    repo_name = body.name.strip() if body.name and body.name.strip() else info["name"]
    branch = body.branch.strip() if body.branch else "main"

    clean_url = validated_url.rstrip("/")
    base_clean = clean_url[:-4] if clean_url.endswith(".git") else clean_url
    url_variants = [base_clean, f"{base_clean}.git"]

    existing = (
        db.query(Repository)
        .filter(
            func.lower(Repository.url).in_([u.lower() for u in url_variants]),
            Repository.branch == branch,
        )
        .first()
    )

    if existing:
        if body.name and body.name.strip():
            existing.name = body.name.strip()
        if not existing.owner:
            existing.owner = info.get("owner")
        existing.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(existing)
        return existing

    repo = Repository(
        name=repo_name,
        owner=info.get("owner"),
        url=validated_url,
        branch=branch,
        user_id=body.user_id,
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return repo


def is_test_fixture(repo: Repository) -> bool:
    """Identify if a repository record is an ephemeral test fixture or pytest scratchpad."""
    url = (repo.url or "").lower()
    path = (repo.local_path or "").lower()
    name = (repo.name or "").lower()

    fixture_markers = [
        "pytest-of-",
        "appdata\\local\\temp",
        "appdata/local/temp",
        "changeradar_audit_",
        "changeradar_test_",
        "changeradar_ci_",
        "\\det_click",
        "/det_click",
        "tmpec7y229k",
        "test_rag_api_endpoints",
    ]
    if any(marker in url or marker in path for marker in fixture_markers):
        return True

    fixture_names = {
        "audit-python-analytics",
        "audit-typescript-frontend",
        "audit-polyglot-go-python",
        "audit-empty-repo",
        "audit-unsupported-ext",
        "det_ts_repo",
        "det_go_repo",
        "polyglot_repo",
        "click-det",
        "rag-api-repo",
        "rag_storage_test",
    }
    if name in fixture_names and ("temp" in url or "pytest" in url or "tmp" in url or "test" in url):
        return True

    return False


@router.get("", response_model=List[RepositoryResponse])
def list_repositories(
    db: Session = Depends(get_db),
    user_id: Optional[str] = None,
    include_fixtures: bool = False,
):
    """List all registered repositories with their current indexing status and metrics.

    By default, filters out ephemeral test fixtures to preserve a clean repository management experience.
    Pass include_fixtures=true to retrieve all records.
    """
    query = db.query(Repository)
    if user_id:
        query = query.filter((Repository.user_id == user_id) | (Repository.user_id.is_(None)))
    repos = query.order_by(Repository.created_at.desc()).all()

    # Deduplicate by canonical (URL, branch) to avoid cluttering dropdown with duplicates
    seen: set[tuple[str, str]] = set()
    deduped: list[Repository] = []

    for r in repos:
        if not include_fixtures and is_test_fixture(r):
            continue

        clean_url = r.url.rstrip("/")
        if clean_url.endswith(".git"):
            clean_url = clean_url[:-4]
        key = (clean_url.lower(), r.branch.lower())

        if key not in seen:
            seen.add(key)
            if not r.owner and r.url:
                try:
                    r.owner = parse_repo_info(r.url)["owner"]
                except Exception:
                    pass
            if r.status == "indexed" and r.files_count == 0:
                r.files_count = db.query(RepositoryFile).filter(RepositoryFile.repository_id == r.id).count()
                r.functions_count = db.query(CodeSymbol).filter(CodeSymbol.repository_id == r.id, CodeSymbol.symbol_type.in_(["function", "method"])).count()
                r.classes_count = db.query(CodeSymbol).filter(CodeSymbol.repository_id == r.id, CodeSymbol.symbol_type == "class").count()
                r.dependencies_count = db.query(Dependency).filter(Dependency.repository_id == r.id).count()
            deduped.append(r)

    return deduped


@router.get("/{repo_id}", response_model=RepositoryResponse)
def get_repository(repo_id: str, db: Session = Depends(get_db)):
    """Retrieve a single repository by ID."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )
    return repo


@router.get("/{repo_id}/files")
def list_repository_files(repo_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Retrieve all indexed files for a repository."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )
    files = db.query(RepositoryFile).filter(RepositoryFile.repository_id == repo_id).all()
    return {
        "repository_id": repo_id,
        "name": repo.name,
        "total_files": len(files),
        "files": [
            {
                "file_path": f.file_path,
                "language": f.language,
                "commit_sha": f.commit_sha,
                "size_bytes": f.size_bytes,
            }
            for f in files
        ],
    }


@router.get("/{repo_id}/summary")
def get_repository_summary(repo_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Retrieve indexing summary metrics, counts, and top symbols for a repository."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )

    files_count = db.query(RepositoryFile).filter(RepositoryFile.repository_id == repo_id).count()
    functions_count = (
        db.query(CodeSymbol)
        .filter(
            CodeSymbol.repository_id == repo_id,
            CodeSymbol.symbol_type.in_(["function", "method"]),
        )
        .count()
    )
    classes_count = (
        db.query(CodeSymbol)
        .filter(
            CodeSymbol.repository_id == repo_id,
            CodeSymbol.symbol_type == "class",
        )
        .count()
    )
    dependencies_count = db.query(Dependency).filter(Dependency.repository_id == repo_id).count()

    top_functions = [
        s.symbol_name
        for s in db.query(CodeSymbol)
        .filter(
            CodeSymbol.repository_id == repo_id,
            CodeSymbol.symbol_type.in_(["function", "method"]),
        )
        .limit(10)
        .all()
    ]

    top_classes = [
        s.symbol_name
        for s in db.query(CodeSymbol)
        .filter(
            CodeSymbol.repository_id == repo_id,
            CodeSymbol.symbol_type == "class",
        )
        .limit(10)
        .all()
    ]

    test_files = [
        f.file_path
        for f in db.query(RepositoryFile)
        .filter(
            RepositoryFile.repository_id == repo_id,
            RepositoryFile.file_path.like("%test%"),
        )
        .limit(10)
        .all()
    ]

    return {
        "repository_id": repo.id,
        "name": repo.name,
        "url": repo.url,
        "branch": repo.branch,
        "commit_sha": repo.commit_sha,
        "status": repo.status,
        "files_count": files_count,
        "functions_count": functions_count,
        "classes_count": classes_count,
        "dependencies_count": dependencies_count,
        "top_functions": top_functions,
        "top_classes": top_classes,
        "test_files": test_files,
    }


@router.delete("/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_repository(repo_id: str, db: Session = Depends(get_db)):
    """Delete a repository by ID."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )
    from app.services.indexer_service import delete_repository_safely
    delete_repository_safely(repo_id, db)


@router.post("/{repo_id}/index")
def trigger_indexing(
    repo_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Trigger background indexing for a repository."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )
    background_tasks.add_task(indexer_service.index_repository, repo_id)
    return {"message": "Indexing started", "repo_id": repo_id}


@router.get("/{repo_id}/graph")
def get_repository_graph(
    repo_id: str,
    language: str | None = None,
    max_nodes: int = 250,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Retrieve full indexed dependency graph for a repository (Phase 14)."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )

    from app.services.change_analysis_service import _detect_symbol_language, _get_code_preview

    # Normalize parameters if called directly
    if hasattr(language, "default"):
        language = language.default
    if hasattr(max_nodes, "default"):
        max_nodes = max_nodes.default if max_nodes.default is not None else 250
    if not isinstance(language, str):
        language = None
    if not isinstance(max_nodes, int):
        max_nodes = 250

    sym_query = db.query(CodeSymbol).filter(CodeSymbol.repository_id == repo_id)
    symbols = sym_query.limit(max_nodes).all()
    sym_map = {s.id: s for s in symbols}
    sym_ids = set(sym_map.keys())

    deps = (
        db.query(Dependency)
        .filter(
            Dependency.repository_id == repo_id,
            Dependency.caller_id.in_(sym_ids),
            Dependency.callee_id.in_(sym_ids),
        )
        .all()
    )

    nodes = []
    for s in symbols:
        lang = _detect_symbol_language(s.file_path)
        if language and lang.lower() != language.lower():
            continue
        is_test = "test" in (s.file_path or "").lower() or (s.symbol_name or "").lower().startswith("test")
        preview = _get_code_preview(repo.local_path, s.file_path, s.start_line, s.end_line)
        nodes.append({
            "id": s.id,
            "label": s.symbol_name,
            "name": s.symbol_name,
            "file": s.file_path.replace("\\", "/"),
            "path": s.file_path.replace("\\", "/"),
            "language": lang,
            "type": s.symbol_type or "function",
            "symbol_type": s.symbol_type or "function",
            "role": "test" if is_test else "unaffected",
            "impact_status": "test" if is_test else "unaffected",
            "change_type": "unchanged",
            "risk": "low" if is_test else "none",
            "risk_level": "low" if is_test else "none",
            "risk_score": 0.0,
            "distance": 0,
            "start_line": s.start_line,
            "end_line": s.end_line,
            "lines": f"Lines {s.start_line}-{s.end_line}" if s.start_line else "",
            "source_location": f"{s.file_path}:{s.start_line}-{s.end_line}" if s.start_line else s.file_path,
            "confidence": "confirmed",
            "relationship": "Indexed Component",
            "explanation": f"Indexed repository symbol in {s.file_path}.",
            "is_test": is_test,
            "code_preview": preview,
            "metadata": {"role": "unaffected", "language": lang},
        })

    valid_node_ids = {n["id"] for n in nodes}
    edges = []
    for d in deps:
        if d.caller_id in valid_node_ids and d.callee_id in valid_node_ids:
            edges.append({
                "id": f"edge-{d.caller_id}-{d.callee_id}",
                "source": d.caller_id,
                "target": d.callee_id,
                "from": d.caller_id,
                "to": d.callee_id,
                "source_label": sym_map[d.caller_id].symbol_name,
                "target_label": sym_map[d.callee_id].symbol_name,
                "relationship": (d.dependency_type or "CALLS").upper(),
                "edge_type": (d.dependency_type or "CALLS").upper(),
                "confidence": getattr(d, "confidence", None) or "confirmed",
                "status": "unchanged",
            })

    return {
        "repository_id": repo.id,
        "name": repo.name,
        "total_nodes": len(nodes),
        "total_edges": len(edges),
        "nodes": nodes,
        "edges": edges,
    }


# ---------------------------------------------------------------------------
# Phase 16: Repository Architecture & Code Quality Endpoints
# ---------------------------------------------------------------------------

@router.get("/{repo_id}/architecture")
def get_repository_architecture(
    repo_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Retrieve full repository structure, module dependency graph, and circular dependencies (Phase 16)."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )

    from app.models.architecture_report import ArchitectureReport
    from app.services.architecture_service import run_repository_architecture_analysis

    report = db.query(ArchitectureReport).filter_by(repository_id=repo_id).first()
    if not report:
        report = run_repository_architecture_analysis(repo_id, db)
    elif report.structure_summary and ("total_functions" not in report.structure_summary or "directory_tree" not in report.structure_summary):
        # Refresh cached architecture report with language-aware symbol & tree metrics
        from app.models.repository_file import RepositoryFile
        from app.models.code_symbol import CodeSymbol
        from app.services.architecture_service import analyze_repository_structure
        files = db.query(RepositoryFile).filter_by(repository_id=repo_id).all()
        symbols = db.query(CodeSymbol).filter_by(repository_id=repo_id).all()
        struct = analyze_repository_structure(repo.local_path or "", files, symbols)
        report.structure_summary = struct
        db.commit()
        db.refresh(report)

    # Build React Flow compatible module graph
    module_coupling = report.module_coupling or {}
    circular_deps = report.circular_dependencies or []

    # Track circular edges for highlighting
    circular_pairs = set()
    for c_info in circular_deps:
        mod_list = c_info.get("modules", [])
        if len(mod_list) >= 2:
            for i in range(len(mod_list)):
                src = mod_list[i]
                dst = mod_list[(i + 1) % len(mod_list)]
                circular_pairs.add((src, dst))

    nodes = []
    module_coupling_list = []
    for mod_name, c_data in module_coupling.items():
        is_hub = (c_data.get("afferent_coupling", 0) + c_data.get("efferent_coupling", 0)) > 10
        instability = c_data.get("instability", 0.0)
        status_val = "stable" if instability <= 0.3 else ("unstable" if instability >= 0.7 else "balanced")

        module_coupling_list.append({
            "module": mod_name,
            "afferent_coupling": c_data.get("afferent_coupling", 0),
            "efferent_coupling": c_data.get("efferent_coupling", 0),
            "instability": instability,
            "status": status_val,
            "depends_on": c_data.get("depends_on", []),
            "depended_on_by": c_data.get("depended_on_by", []),
        })

        nodes.append({
            "id": f"mod-{mod_name}",
            "label": mod_name,
            "name": mod_name,
            "type": "module",
            "symbol_type": "module",
            "afferent_coupling": c_data.get("afferent_coupling", 0),
            "efferent_coupling": c_data.get("efferent_coupling", 0),
            "instability": instability,
            "is_hub": is_hub,
            "risk_level": "high" if is_hub else "none",
            "metadata": c_data,
        })

    edges = []
    for src_mod, c_data in module_coupling.items():
        for dst_mod in c_data.get("depends_on", []):
            is_circ = (src_mod, dst_mod) in circular_pairs
            edges.append({
                "id": f"mod-edge-{src_mod}-{dst_mod}",
                "source": f"mod-{src_mod}",
                "target": f"mod-{dst_mod}",
                "source_label": src_mod,
                "target_label": dst_mod,
                "is_circular": is_circ,
                "edge_type": "CIRCULAR_DEPENDENCY" if is_circ else "MODULE_DEPENDS_ON",
                "relationship": "CIRCULAR" if is_circ else "DEPENDS_ON",
            })

    return {
        "repository_id": repo.id,
        "name": repo.name,
        "commit_sha": report.commit_sha,
        "structure": report.structure_summary,
        "structure_summary": report.structure_summary,
        "module_coupling": report.module_coupling,
        "module_coupling_list": module_coupling_list,
        "circular_dependencies": report.circular_dependencies,
        "module_graph": {
            "total_nodes": len(nodes),
            "total_edges": len(edges),
            "nodes": nodes,
            "edges": edges,
        },
        "created_at": report.created_at.isoformat() if report.created_at else None,
    }


@router.get("/{repo_id}/code-quality")
def get_repository_code_quality(
    repo_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Retrieve maintainability metrics, complexity distribution, code smells, and duplicates (Phase 16)."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )

    from app.models.architecture_report import ArchitectureReport
    from app.models.code_smell import CodeSmell
    from app.services.architecture_service import run_repository_architecture_analysis

    report = db.query(ArchitectureReport).filter_by(repository_id=repo_id).first()
    if not report:
        report = run_repository_architecture_analysis(repo_id, db)
    elif report.structure_summary and ("total_functions" not in report.structure_summary or "directory_tree" not in report.structure_summary):
        # Refresh cached architecture report with language-aware symbol & tree metrics
        from app.models.repository_file import RepositoryFile
        from app.models.code_symbol import CodeSymbol
        from app.services.architecture_service import analyze_repository_structure
        files = db.query(RepositoryFile).filter_by(repository_id=repo_id).all()
        symbols = db.query(CodeSymbol).filter_by(repository_id=repo_id).all()
        struct = analyze_repository_structure(repo.local_path or "", files, symbols)
        report.structure_summary = struct
        db.commit()
        db.refresh(report)

    smells_records = (
        db.query(CodeSmell)
        .filter_by(repository_id=repo_id)
        .order_by(CodeSmell.created_at.desc())
        .all()
    )

    smells = [
        {
            "id": s.id,
            "file_path": s.file_path,
            "symbol_name": s.symbol_name,
            "start_line": s.start_line,
            "end_line": s.end_line,
            "smell_type": s.smell_type,
            "severity": s.severity,
            "message": s.message,
            "evidence": s.evidence,
        }
        for s in smells_records
    ]

    # Format duplicate groups into clone pairs for consumer compatibility
    dup_summary = dict(report.duplication_summary or {})
    duplicate_groups = dup_summary.get("duplicate_groups", [])
    clones = []
    for grp in duplicate_groups:
        occs = grp.get("occurrences", [])
        if len(occs) >= 2:
            clones.append({
                "file_1": occs[0].get("file_path", "unknown"),
                "start_line_1": occs[0].get("start_line", 1),
                "end_line_1": occs[0].get("end_line", 1),
                "file_2": occs[1].get("file_path", "unknown"),
                "start_line_2": occs[1].get("start_line", 1),
                "end_line_2": occs[1].get("end_line", 1),
                "lines_count": grp.get("lines_count", 6),
                "similarity": 1.0,
            })
    dup_summary["clones"] = clones
    dup_summary["clone_pairs_count"] = len(clones)
    dup_summary["duplicated_blocks_count"] = dup_summary.get("duplicate_groups_count", len(duplicate_groups))

    complexity_summary = dict(report.complexity_summary or {})
    score_breakdown = complexity_summary.get("score_breakdown")
    if not score_breakdown:
        score_breakdown = {
            "architecture_score": round(report.maintainability_index, 1),
            "complexity_score": round(report.maintainability_index, 1),
            "cleanliness_score": round(report.maintainability_index, 1),
        }

    return {
        "repository_id": repo.id,
        "name": repo.name,
        "maintainability_index": report.maintainability_index,
        "maintainability_rating": report.maintainability_rating,
        "maintainability_breakdown": score_breakdown,
        "score_breakdown": score_breakdown,
        "complexity_summary": complexity_summary,
        "duplication_summary": dup_summary,
        "total_smells_count": len(smells),
        "code_smells_count": len(smells),
        "smells": smells,
        "code_smells": smells,
        "created_at": report.created_at.isoformat() if report.created_at else None,
    }


@router.post("/{repo_id}/architecture/analyze")
def trigger_architecture_analysis(
    repo_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Manually re-run architecture and code quality analysis."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )

    from app.services.architecture_service import run_repository_architecture_analysis
    report = run_repository_architecture_analysis(repo_id, db)

    return {
        "message": "Architecture analysis complete",
        "repository_id": repo_id,
        "maintainability_index": report.maintainability_index,
        "maintainability_rating": report.maintainability_rating,
        "smells_count": report.smells_count,
    }


# ===========================================================================
# Phase 17: Security & Dependency Vulnerability Endpoints
# ===========================================================================

@router.get("/{repo_id}/security")
def get_repository_security_report(
    repo_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Retrieve security audit summary, findings counts, and scan status (Phase 17)."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )

    from app.models.security_report import SecurityReport
    from app.services.security_analysis_service import run_repository_security_analysis

    report = db.query(SecurityReport).filter_by(repository_id=repo_id).first()
    if not report:
        report, _ = run_repository_security_analysis(repo_id, db)

    return {
        "repository_id": repo.id,
        "name": repo.name,
        "total_findings": report.total_findings,
        "critical_count": report.critical_count,
        "high_count": report.high_count,
        "medium_count": report.medium_count,
        "low_count": report.low_count,
        "info_count": report.info_count,
        "sast_count": report.sast_count,
        "sca_count": report.sca_count,
        "scan_status": report.scan_status,
        "category_summary": report.category_summary or {},
        "sca_summary": report.sca_summary or {},
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "updated_at": report.updated_at.isoformat() if report.updated_at else None,
    }


@router.get("/{repo_id}/security/findings")
def get_repository_security_findings(
    repo_id: str,
    severity: Optional[str] = None,
    finding_type: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Retrieve filterable list of security and dependency findings (Phase 17)."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )

    from app.models.security_finding import SecurityFinding
    from app.models.security_report import SecurityReport
    from app.services.security_analysis_service import run_repository_security_analysis

    # Trigger scan if not analyzed yet
    existing_report = db.query(SecurityReport).filter_by(repository_id=repo_id).first()
    if not existing_report:
        run_repository_security_analysis(repo_id, db)

    query = db.query(SecurityFinding).filter(SecurityFinding.repository_id == repo_id)

    if severity:
        query = query.filter(SecurityFinding.severity == severity.lower())
    if finding_type:
        query = query.filter(SecurityFinding.finding_type == finding_type.lower())
    if category:
        query = query.filter(SecurityFinding.category == category.lower())
    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            (SecurityFinding.title.ilike(term))
            | (SecurityFinding.file_path.ilike(term))
            | (SecurityFinding.package_name.ilike(term))
            | (SecurityFinding.cve_id.ilike(term))
            | (SecurityFinding.ghsa_id.ilike(term))
        )

    total_matched = query.count()
    records = query.order_by(SecurityFinding.created_at.desc()).offset(offset).limit(limit).all()

    findings = [
        {
            "id": r.id,
            "rule_id": r.rule_id,
            "finding_type": r.finding_type,
            "category": r.category,
            "severity": r.severity,
            "confidence": r.confidence,
            "title": r.title,
            "description": r.description,
            "file_path": r.file_path,
            "start_line": r.start_line,
            "end_line": r.end_line,
            "symbol_name": r.symbol_name,
            "matched_pattern": r.matched_pattern,
            "evidence": r.evidence,
            "suggested_remediation": r.suggested_remediation,
            "cve_id": r.cve_id,
            "ghsa_id": r.ghsa_id,
            "package_name": r.package_name,
            "installed_version": r.installed_version,
            "fixed_version": r.fixed_version,
            "advisory_url": r.advisory_url,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in records
    ]

    return {
        "repository_id": repo_id,
        "total_matched": total_matched,
        "limit": limit,
        "offset": offset,
        "findings": findings,
    }


@router.post("/{repo_id}/security/analyze")
def trigger_security_analysis(
    repo_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Manually re-run SAST and SCA security analysis."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found",
        )

    from app.services.security_analysis_service import run_repository_security_analysis
    report, findings = run_repository_security_analysis(repo_id, db)

    return {
        "message": "Security analysis complete",
        "repository_id": repo_id,
        "total_findings": report.total_findings,
        "critical_count": report.critical_count,
        "high_count": report.high_count,
        "medium_count": report.medium_count,
        "low_count": report.low_count,
        "sast_count": report.sast_count,
        "sca_count": report.sca_count,
        "scan_status": report.scan_status,
    }
