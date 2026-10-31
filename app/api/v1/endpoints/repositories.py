from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.exceptions import RepositoryNotFoundError
from app.database import get_db
from app.models.repository import Repository
from app.schemas.repository import RepositoryCreate, RepositoryList, RepositoryResponse
from app.services import indexer_service

router = APIRouter()


@router.post("", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED)
def create_repository(body: RepositoryCreate, db: Session = Depends(get_db)):
    """Register a new repository."""
    repo = Repository(
        name=body.name,
        url=body.url,
        user_id=body.user_id,
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return repo


@router.get("", response_model=RepositoryList)
def list_repositories(db: Session = Depends(get_db)):
    """List all repositories."""
    repos = db.query(Repository).all()
    return RepositoryList(repositories=repos, total=len(repos))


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
    background_tasks.add_task(indexer_service.index_repository, repo_id, db)
    return {"message": "Indexing started", "repo_id": repo_id}
