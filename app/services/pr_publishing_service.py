"""Pull Request Results Publishing Service for GitHub (Phase 19.5).

Orchestrates publishing deterministic ChangeRadar PR analysis results directly to GitHub:
1. Markdown PR summary comments with idempotent upsertion (prevents duplicate comments).
2. Commit status checks associated with the exact analyzed head SHA.
3. Stale analysis detection and repository isolation.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.exceptions import (
    ChangeRadarException,
    GitHubAPIError,
    GitHubAuthenticationError,
    GitHubPermissionError,
    GitHubRateLimitExceededError,
    GitHubResourceNotFoundError,
    RepositoryNotFoundError,
)
from app.models.pull_request import PullRequest
from app.models.pull_request_analysis import PullRequestAnalysis
from app.models.repository import Repository
from app.services import pr_analysis_service
from app.services.github_client import GitHubClient, get_github_client
from app.services.pull_request_service import _resolve_repo_coordinates

logger = logging.getLogger(__name__)

CHANGERADAR_COMMENT_MARKER = "<!-- ChangeRadar Analysis -->"
COMMIT_STATUS_CONTEXT = "changeradar/risk-policy"

VERDICT_STATUS_MAP = {
    "PASSED": "success",
    "WARNING": "success",
    "FAILED": "failure",
}


def format_pr_analysis_comment(
    analysis: PullRequestAnalysis,
    repo: Repository,
    pr: PullRequest,
) -> str:
    """Format deterministic PR analysis results into a clean, markdown PR summary comment."""
    verdict = analysis.policy_status
    if verdict == "PASSED":
        verdict_badge = "✅ **PASSED**"
    elif verdict == "WARNING":
        verdict_badge = "⚠️ **WARNING**"
    elif verdict == "FAILED":
        verdict_badge = "❌ **FAILED**"
    else:
        verdict_badge = f"❓ **{verdict}**"

    impact = analysis.impact_summary or {}
    details = analysis.details or {}
    policy_eval = analysis.policy_evaluation or {}

    changed_files_count = impact.get("changed_files_count", 0)
    directly_affected_count = impact.get("directly_affected_count", 0)
    total_blast_radius = impact.get("total_blast_radius", 0)
    max_depth = impact.get("max_dependency_depth", 0)
    breaking_changes = impact.get("breaking_changes", [])
    rules_triggered = policy_eval.get("rules_triggered", [])
    suggested_verifications = details.get("suggested_verifications", [])

    lines = [
        CHANGERADAR_COMMENT_MARKER,
        "## 🛰️ ChangeRadar Analysis Summary",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
        f"| **Policy Gate Verdict** | {verdict_badge} |",
        f"| **Overall Risk Score** | **{analysis.risk_score:.1f} / 100** ({analysis.overall_risk.upper()}) |",
        f"| **Analyzed Base Commit** | `{analysis.base_sha[:8]}` |",
        f"| **Analyzed Head Commit** | `{analysis.head_sha[:8]}` |",
        f"| **Changed Files** | {changed_files_count} |",
        f"| **Directly Affected Components** | {directly_affected_count} |",
        f"| **Transitive Blast Radius** | {total_blast_radius} component(s) |",
        f"| **Max Dependency Depth** | {max_depth} hop(s) |",
        "",
    ]

    # Breaking API Changes Section
    if breaking_changes:
        lines.append("### ⚠️ Breaking API Changes Detected")
        lines.append("| Symbol | File | Reason |")
        lines.append("| :--- | :--- | :--- |")
        for b in breaking_changes[:10]:
            name = b.get("name", "unknown")
            file_path = b.get("file_path", "-")
            reason = b.get("reason", "Breaking change")
            lines.append(f"| `{name}` | `{file_path}` | {reason} |")
        lines.append("")

    # Triggered Policy Rules Section
    if rules_triggered:
        lines.append("### 📋 Triggered Policy Rules")
        for r in rules_triggered:
            r_name = r.get("name", r.get("signal", "Rule"))
            severity = r.get("severity", "INFO")
            expl = r.get("explanation", "")
            lines.append(f"- **{r_name}** (`{severity}`): {expl}")
        lines.append("")
    else:
        lines.append("### 📋 Policy Evaluation")
        lines.append("All configured RiskPolicy gates satisfied with zero violations.")
        lines.append("")

    # Suggested Tests / Verifications
    if suggested_verifications:
        lines.append("### 🧪 Suggested Verification Actions")
        for v in suggested_verifications[:5]:
            lines.append(f"- {v}")
        lines.append("")

    # Footer
    lines.append("---")
    lines.append("*Published deterministically by ChangeRadar CI/CD Integration. Zero AI hallucinations.*")

    return "\n".join(lines)


def map_policy_verdict_to_status(
    analysis: PullRequestAnalysis,
) -> Tuple[str, str]:
    """Map RiskPolicy verdict to valid GitHub commit status check state and description.

    GitHub REST API Create a commit status endpoint strictly accepts:
    'error', 'failure', 'pending', 'success'.

    Mapping:
    - PASSED -> 'success'
    - WARNING -> 'success' with description clearly indicating warnings and review recommended
    - FAILED -> 'failure'
    - Analysis error -> 'error'

    Returns:
        tuple[str, str]: (status_state, description)
    """
    if analysis.status != "completed":
        return "error", f"ChangeRadar analysis {analysis.status}"

    verdict = analysis.policy_status
    risk = analysis.risk_score

    if verdict == "PASSED":
        return "success", f"ChangeRadar: PASSED (Risk: {risk:.1f}/100)"
    elif verdict == "WARNING":
        return "success", f"ChangeRadar: WARNINGS detected (Risk: {risk:.1f}/100) - review recommended"
    elif verdict == "FAILED":
        return "failure", f"ChangeRadar: FAILED (Risk: {risk:.1f}/100)"
    else:
        return "error", f"Unknown policy verdict: {verdict}"


def publish_pr_analysis(
    repo_id: str,
    pr_number: int,
    db: Session,
    client: Optional[GitHubClient] = None,
    analysis_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Publish deterministic PR analysis results to GitHub (PR comment + commit status).

    Args:
        repo_id: Repository ID in ChangeRadar.
        pr_number: Pull Request number.
        db: SQLAlchemy session.
        client: Optional pre-configured GitHubClient.
        analysis_id: Optional explicit analysis ID; if None, uses latest analysis for PR.

    Returns:
        dict: Publishing summary matching PullRequestPublishResponse.
    """
    # 1. Verify Repository
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise RepositoryNotFoundError(repo_id)

    owner, repo_name = _resolve_repo_coordinates(repo)

    # 2. Verify Pull Request
    pr = (
        db.query(PullRequest)
        .filter(
            PullRequest.repository_id == repo_id,
            PullRequest.pr_number == pr_number,
        )
        .first()
    )
    if not pr:
        raise ChangeRadarException(f"Pull request #{pr_number} not found for repository '{repo_id}'.")

    # 3. Retrieve Analysis Record
    if analysis_id:
        analysis = (
            db.query(PullRequestAnalysis)
            .filter(
                PullRequestAnalysis.id == analysis_id,
                PullRequestAnalysis.repository_id == repo_id,
                PullRequestAnalysis.pr_number == pr_number,
            )
            .first()
        )
    else:
        analysis = pr_analysis_service.get_pr_analysis(
            repo_id=repo_id,
            pr_number=pr_number,
            db=db,
        )

    if not analysis:
        raise ChangeRadarException(
            f"No analysis found for pull request #{pr_number} on repository '{repo_id}'. Run analysis first."
        )

    # 4. Stale Analysis Check
    if pr.head_sha != analysis.head_sha:
        raise ChangeRadarException(
            f"Cannot publish stale analysis: PR #{pr_number} head SHA is '{pr.head_sha[:8]}', "
            f"but analysis was performed on '{analysis.head_sha[:8]}'. Run fresh analysis first."
        )

    gh_client = client or get_github_client()

    errors: List[str] = []
    comment_published = False
    comment_action: Optional[str] = None
    comment_id: Optional[int] = None
    comment_url: Optional[str] = None

    status_published = False
    status_state: Optional[str] = None

    # 5. Comment Upsertion (Idempotent)
    comment_body = format_pr_analysis_comment(analysis, repo, pr)
    try:
        existing_comments = gh_client.list_issue_comments(owner, repo_name, pr_number)
        target_comment = None
        for c in existing_comments:
            if CHANGERADAR_COMMENT_MARKER in c.get("body", ""):
                target_comment = c
                break

        if target_comment:
            c_id = target_comment["id"]
            res_comment = gh_client.update_issue_comment(owner, repo_name, c_id, comment_body)
            comment_action = "updated"
            comment_id = res_comment.get("id", c_id)
            comment_url = res_comment.get("html_url")
        else:
            res_comment = gh_client.create_issue_comment(owner, repo_name, pr_number, comment_body)
            comment_action = "created"
            comment_id = res_comment.get("id")
            comment_url = res_comment.get("html_url")

        comment_published = True
        logger.info(
            "Successfully %s ChangeRadar PR comment on %s/%s PR #%d (comment_id=%s)",
            comment_action,
            owner,
            repo_name,
            pr_number,
            comment_id,
        )
    except (
        GitHubAuthenticationError,
        GitHubPermissionError,
        GitHubRateLimitExceededError,
        GitHubResourceNotFoundError,
        GitHubAPIError,
    ) as exc:
        err_msg = f"Comment publishing failed: {exc.message}"
        logger.warning(err_msg)
        errors.append(err_msg)
    except Exception as exc:
        err_msg = f"Unexpected comment publishing error: {exc}"
        logger.warning(err_msg)
        errors.append(err_msg)

    # 6. Commit Status Check Publication
    state_to_post, desc = map_policy_verdict_to_status(analysis)
    status_state = state_to_post
    try:
        res_status = gh_client.create_commit_status(
            owner=owner,
            repo=repo_name,
            sha=analysis.head_sha,
            state=state_to_post,
            description=desc,
            context=COMMIT_STATUS_CONTEXT,
        )
        status_published = True
        logger.info(
            "Successfully published commit status check '%s' on %s/%s commit %s (state=%s)",
            COMMIT_STATUS_CONTEXT,
            owner,
            repo_name,
            analysis.head_sha[:8],
            state_to_post,
        )
    except (
        GitHubAuthenticationError,
        GitHubPermissionError,
        GitHubRateLimitExceededError,
        GitHubResourceNotFoundError,
        GitHubAPIError,
    ) as exc:
        err_msg = f"Commit status check publishing failed: {exc.message}"
        logger.warning(err_msg)
        errors.append(err_msg)
    except Exception as exc:
        err_msg = f"Unexpected commit status check error: {exc}"
        logger.warning(err_msg)
        errors.append(err_msg)

    # 7. Evaluate Overall Status
    if comment_published and status_published:
        overall_status = "published"
    elif comment_published or status_published:
        overall_status = "partially_published"
    else:
        overall_status = "failed"

    now = datetime.utcnow()

    # 8. Record Publishing Metadata in Analysis
    details_copy = dict(analysis.details or {})
    details_copy["publishing"] = {
        "published_at": now.isoformat(),
        "overall_status": overall_status,
        "comment_id": comment_id,
        "comment_action": comment_action,
        "comment_published": comment_published,
        "status_published": status_published,
        "status_state": status_state,
        "head_sha": analysis.head_sha,
        "errors": errors,
    }
    analysis.details = details_copy
    db.commit()

    return {
        "repository_id": repo.id,
        "pr_number": pr_number,
        "head_sha": analysis.head_sha,
        "overall_status": overall_status,
        "comment_published": comment_published,
        "comment_action": comment_action,
        "comment_id": comment_id,
        "comment_url": comment_url,
        "status_published": status_published,
        "status_state": status_state,
        "errors": errors,
        "published_at": now,
    }
