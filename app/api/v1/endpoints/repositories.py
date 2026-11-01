from typing import Any, Dict, List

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


@router.get("", response_model=List[RepositoryResponse])
def list_repositories(db: Session = Depends(get_db)):
    """List all registered repositories with their current indexing status and metrics."""
    repos = db.query(Repository).order_by(Repository.created_at.desc()).all()
    # Deduplicate by canonical (URL, branch) to avoid cluttering dropdown with duplicates
    seen: set[tuple[str, str]] = set()
    deduped: list[Repository] = []

    for r in repos:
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
    db.delete(repo)
    db.commit()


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
