"""Unified Security Analysis Orchestrator for ChangeRadar.

Orchestrates deterministic Static Application Security Testing (SAST)
and Software Composition Analysis (SCA) dependency vulnerability scanning.
Persists results and maintains strict multi-tenant repository isolation.
"""

import logging
import os
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.repository import Repository
from app.models.repository_file import RepositoryFile
from app.models.security_finding import SecurityFinding
from app.models.security_report import SecurityReport
from app.services.dependency_scanner import run_sca_scan
from app.services.sast_scanner import run_sast_scan

logger = logging.getLogger(__name__)


def run_repository_security_analysis(
    repository_id: str,
    db: Session,
    allow_network: bool = True,
) -> Tuple[SecurityReport, List[SecurityFinding]]:
    """Execute complete SAST and SCA security analysis for a repository.

    Args:
        repository_id: Database ID of target repository.
        db: SQLAlchemy database session.
        allow_network: Whether to allow outbound OSV queries if needed.

    Returns:
        (SecurityReport, List[SecurityFinding])
    """
    repo = db.query(Repository).filter(Repository.id == repository_id).first()
    if not repo:
        raise ValueError(f"Repository '{repository_id}' does not exist.")

    repo_root = repo.local_path or "."
    if not os.path.exists(repo_root):
        logger.warning(f"Repository local path '{repo_root}' not found on disk. Scanning with fallback.")
        repo_root = "."

    repo_files = db.query(RepositoryFile).filter_by(repository_id=repository_id).all()

    # 1. Execute SAST scan
    sast_findings_raw = run_sast_scan(repo_root=repo_root, repository_files=repo_files)

    # 2. Execute SCA scan
    sca_findings_raw, sca_summary = run_sca_scan(
        repo_root=repo_root,
        repository_files=repo_files,
        allow_network=allow_network,
    )

    all_raw_findings = sast_findings_raw + sca_findings_raw

    # 3. Aggregate Severity Counts
    critical_count = 0
    high_count = 0
    medium_count = 0
    low_count = 0
    info_count = 0
    sast_count = len(sast_findings_raw)
    sca_count = len(sca_findings_raw)
    category_summary: Dict[str, int] = {}

    for f in all_raw_findings:
        sev = f.get("severity", "medium").lower()
        if sev == "critical":
            critical_count += 1
        elif sev == "high":
            high_count += 1
        elif sev == "medium":
            medium_count += 1
        elif sev == "low":
            low_count += 1
        else:
            info_count += 1

        cat = f.get("category", "other")
        category_summary[cat] = category_summary.get(cat, 0) + 1

    # 4. Clear old findings for this repository (enforce isolation)
    db.query(SecurityFinding).filter_by(repository_id=repository_id).delete()

    # 5. Insert new SecurityFinding records
    persisted_findings: List[SecurityFinding] = []
    for f in all_raw_findings:
        finding_obj = SecurityFinding(
            repository_id=repository_id,
            rule_id=f["rule_id"],
            finding_type=f["finding_type"],
            category=f["category"],
            severity=f["severity"],
            confidence=f.get("confidence", "high"),
            title=f["title"],
            description=f["description"],
            file_path=f["file_path"],
            start_line=f.get("start_line"),
            end_line=f.get("end_line"),
            symbol_name=f.get("symbol_name"),
            matched_pattern=f.get("matched_pattern"),
            evidence=f.get("evidence"),
            suggested_remediation=f.get("suggested_remediation"),
            cve_id=f.get("cve_id"),
            ghsa_id=f.get("ghsa_id"),
            package_name=f.get("package_name"),
            installed_version=f.get("installed_version"),
            fixed_version=f.get("fixed_version"),
            advisory_url=f.get("advisory_url"),
        )
        db.add(finding_obj)
        persisted_findings.append(finding_obj)

    # 6. Update or Insert SecurityReport
    report = db.query(SecurityReport).filter_by(repository_id=repository_id).first()
    if not report:
        report = SecurityReport(repository_id=repository_id)
        db.add(report)

    report.commit_sha = repo.commit_sha
    report.total_findings = len(all_raw_findings)
    report.critical_count = critical_count
    report.high_count = high_count
    report.medium_count = medium_count
    report.low_count = low_count
    report.info_count = info_count
    report.sast_count = sast_count
    report.sca_count = sca_count
    report.scan_status = "completed"
    report.category_summary = category_summary
    report.sca_summary = sca_summary

    db.commit()
    db.refresh(report)

    return report, persisted_findings
