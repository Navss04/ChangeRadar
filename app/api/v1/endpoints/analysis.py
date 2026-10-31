"""Analysis endpoints: create jobs, poll status, retrieve findings, and generate reports."""

from typing import Any, Dict, List

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.analysis_job import AnalysisJob
from app.models.code_symbol import CodeSymbol
from app.models.impact_finding import ImpactFinding
from app.models.repository import Repository
from app.schemas.analysis import (
    AnalysisJobCreate,
    AnalysisJobResponse,
    ImpactFindingResponse,
)
from app.workers.analysis_worker import run_analysis_job

router = APIRouter()


@router.post("", response_model=AnalysisJobResponse, status_code=status.HTTP_201_CREATED)
def create_analysis_job(
    body: AnalysisJobCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Create a new analysis job and launch it as a background task."""
    repo = db.query(Repository).filter(Repository.id == str(body.repo_id)).first()
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{body.repo_id}' not found",
        )

    job = AnalysisJob(
        repository_id=str(body.repo_id),
        base_commit=body.base_commit,
        head_commit=body.head_commit,
        status="pending",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    background_tasks.add_task(run_analysis_job, job.id, db)
    return job


@router.get("/{job_id}", response_model=AnalysisJobResponse)
def get_analysis_job(job_id: str, db: Session = Depends(get_db)):
    """Return status and metadata for an analysis job."""
    job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis job '{job_id}' not found",
        )
    return job


@router.get("/{job_id}/findings", response_model=List[ImpactFindingResponse])
def get_job_findings(job_id: str, db: Session = Depends(get_db)):
    """Return all ImpactFinding rows for an analysis job."""
    job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis job '{job_id}' not found",
        )
    findings = db.query(ImpactFinding).filter(ImpactFinding.job_id == job_id).all()
    return findings


@router.get("/{job_id}/report")
def get_job_impact_report(job_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Return structured, human-readable Change Impact Report matching Blueprint Section 9."""
    job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis job '{job_id}' not found",
        )

    findings = db.query(ImpactFinding).filter(ImpactFinding.job_id == job_id).all()

    # Resolve symbol details
    affected_components = []
    verifications = []
    metrics = {"evidence_validity_score": 1.0, "unsupported_claim_rate": 0.0}

    for f in findings:
        sym = db.query(CodeSymbol).filter(CodeSymbol.id == f.affected_symbol_id).first()
        sym_name = sym.symbol_name if sym else "unknown"
        fpath = sym.file_path if sym else ""

        affected_components.append({
            "name": sym_name,
            "file": fpath,
            "risk_level": f.risk_level,
            "explanation": f.explanation,
        })
        if f.impact_type == "regression_test" or "test_" in sym_name.lower():
            verifications.append(f"Run test suite for {sym_name} ({fpath})")

        if f.evidence and isinstance(f.evidence, dict) and "metrics" in f.evidence:
            if f.evidence["metrics"]:
                metrics = f.evidence["metrics"]

    if not verifications:
        verifications = [
            "Run unit tests covering modified functions.",
            "Execute integration tests for downstream callers.",
            "Verify edge case boundaries for modified signatures.",
        ]

    return {
        "job_id": job.id,
        "status": job.status,
        "base_commit": job.base_commit,
        "head_commit": job.head_commit,
        "affected_components": affected_components,
        "suggested_verification": verifications,
        "validation_metrics": metrics,
    }
