"""Pydantic v2 schemas for analysis jobs and impact findings."""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel


class AnalysisJobCreate(BaseModel):
    repo_id: UUID
    base_commit: str
    head_commit: str


class AnalysisJobResponse(BaseModel):
    id: str
    repository_id: str
    status: str
    base_commit: str
    head_commit: str
    created_at: datetime
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None

    model_config = {"from_attributes": True}


class ImpactFindingResponse(BaseModel):
    id: str
    job_id: str
    affected_symbol_id: str
    impact_type: str
    risk_level: str
    explanation: Optional[str] = None
    evidence: Optional[Dict[str, Any]] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class AnalysisResultResponse(BaseModel):
    job: AnalysisJobResponse
    findings: List[ImpactFindingResponse]
