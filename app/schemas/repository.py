from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class RepositoryCreate(BaseModel):
    url: str = Field(..., description="Public Git / GitHub repository URL")
    branch: str = Field(default="main", description="Git branch to track and index")
    name: Optional[str] = Field(default=None, description="Optional custom name; derived from URL if omitted")
    user_id: Optional[str] = Field(default=None, description="Optional user ID")


class RepositoryResponse(BaseModel):
    id: str
    name: str
    owner: Optional[str] = None
    url: str
    branch: str = "main"
    commit_sha: Optional[str] = None
    user_id: Optional[str] = None
    local_path: Optional[str] = None
    language: str = "python"
    status: str
    files_count: int = 0
    functions_count: int = 0
    classes_count: int = 0
    dependencies_count: int = 0
    last_indexed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RepositoryList(BaseModel):
    repositories: List[RepositoryResponse]
    total: int
