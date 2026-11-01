"""Background analysis worker: executes ChangeAnalysisService for an AnalysisJob."""

import logging
from typing import Optional
from sqlalchemy.orm import Session

from app.services.change_analysis_service import ChangeAnalysisService

logger = logging.getLogger(__name__)


def run_analysis_job(job_id: str, db: Optional[Session] = None) -> dict:
    """Execute complete deterministic change impact analysis for an AnalysisJob."""
    service = ChangeAnalysisService()
    return service.run_analysis_for_job(job_id, db=db)

