from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel


class RepositoryCreate(BaseModel):
    name: str
    url: str
    user_id: str


class RepositoryResponse(BaseModel):
    id: str
    user_id: str
    name: str
    url: str
    local_path: Optional[str] = None
    language: str
    status: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RepositoryList(BaseModel):
    repositories: List[RepositoryResponse]
    total: int
