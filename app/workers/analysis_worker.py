"""Background analysis worker: executes the ChangeImpactWorkflow for an AnalysisJob."""

import json
import logging
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.exceptions import ChangeRadarException
from app.models.analysis_job import AnalysisJob
from app.models.code_symbol import CodeSymbol
from app.models.impact_finding import ImpactFinding
from app.models.repository import Repository
from app.services import diff_service
from app.workflows.change_impact_workflow import ChangeImpactWorkflow

logger = logging.getLogger(__name__)


async def run_analysis_job(job_id: str, db: Session) -> dict:
    """Execute complete change impact workflow for an AnalysisJob."""
    job: AnalysisJob | None = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
    if job is None:
        raise ChangeRadarException(f"AnalysisJob '{job_id}' not found")

    try:
        job.status = "running"
        db.commit()

        repo: Repository | None = (
            db.query(Repository).filter(Repository.id == job.repository_id).first()
        )
        if repo is None:
            raise ChangeRadarException(f"Repository '{job.repository_id}' not found")

        # Compute line-level diff ranges
        diff_ranges = diff_service.get_git_diff_ranges(
            repo.local_path, job.base_commit, job.head_commit
        )

        # Execute orchestrated workflow
        workflow = ChangeImpactWorkflow()
        final_report = workflow.run(
            repo_id=repo.id,
            base_commit=job.base_commit,
            head_commit=job.head_commit,
            diff_ranges=diff_ranges,
            db=db,
        )

        # Clear any existing findings for this job
        db.query(ImpactFinding).filter(ImpactFinding.job_id == job_id).delete()

        # Persist affected component findings
        symbol_name_to_id = {
            s.symbol_name: s.id
            for s in db.query(CodeSymbol).filter(CodeSymbol.repository_id == repo.id).all()
        }

        for comp in final_report.get("affected_components", []):
            sym_id = symbol_name_to_id.get(comp["symbol_name"])
            if sym_id:
                finding = ImpactFinding(
                    job_id=job_id,
                    affected_symbol_id=sym_id,
                    impact_type="dependency",
                    risk_level=comp.get("risk_level", "low"),
                    explanation=comp.get("explanation", ""),
                    evidence={"metrics": final_report.get("validation_metrics")},
                )
                db.add(finding)

        job.status = "completed"
        job.completed_at = datetime.utcnow()
        db.commit()

        logger.info("Analysis job %s successfully completed via ChangeImpactWorkflow", job_id)
        return final_report

    except Exception as exc:
        logger.exception("Analysis job %s failed: %s", job_id, exc)
        try:
            job.status = "failed"
            job.error_message = str(exc)
            job.completed_at = datetime.utcnow()
            db.commit()
        except Exception:
            db.rollback()
        raise
