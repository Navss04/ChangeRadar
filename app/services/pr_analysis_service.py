"""Pull Request Change-Impact Analysis and RiskPolicy Gate Service (Phase 19.4).

Executes 100% deterministic, AST-backed, and graph-traversing impact analysis
for GitHub Pull Requests. Evaluates results against the repository's active
RiskPolicy to generate PASSED, WARNING, or FAILED gate verdicts.

Strictly zero Gemini, LLM, or external AI dependencies.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.api.v1.endpoints.risk_policies import DEFAULT_POLICY_RULES, _ensure_default_policy
from app.core.exceptions import ChangeRadarException, RepositoryNotFoundError
from app.models.pull_request import PullRequest
from app.models.pull_request_analysis import PullRequestAnalysis
from app.models.repository import Repository
from app.models.risk_policy import RiskPolicy
from app.services import git_service
from app.services.change_analysis_service import ChangeAnalysisService

logger = logging.getLogger(__name__)


def evaluate_risk_policy(
    policy: Optional[RiskPolicy],
    impact_report: Dict[str, Any],
    rules_override: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate deterministic PR impact results against active RiskPolicy rules.

    Args:
        policy: Active RiskPolicy instance, or None to use default policy rules.
        impact_report: Dict containing impact assessment, score_breakdown, modified_symbols,
                       affected_components, recommended_tests, and configuration_changes.
        rules_override: Optional list of rules dicts overriding policy.rules.

    Returns:
        dict: Policy gate evaluation with:
            - policy_id: ID of the evaluated policy (or None if default)
            - policy_name: Name of evaluated policy
            - status: "PASSED" | "WARNING" | "FAILED"
            - risk_score: Evaluated risk score (0-100)
            - rules_evaluated: Details of all active evaluated rules
            - rules_triggered: Details of rules triggered with explanations
            - summary: Human-readable gate verdict summary
    """
    rules: List[Dict[str, Any]]
    if rules_override is not None:
        rules = rules_override
    elif policy and policy.rules:
        rules = list(policy.rules)
    else:
        rules = list(DEFAULT_POLICY_RULES)

    policy_name = policy.name if policy else "Default ChangeRadar Policy"
    policy_id = policy.id if policy else None

    # Extract key impact signals
    risk_score_raw = impact_report.get("risk_score", 0.0)
    # ImpactEngine returns score as float 0.0 - 1.0 (or 0-100 depending on caller)
    risk_score_pts = float(risk_score_raw * 100 if 0.0 < risk_score_raw <= 1.0 else risk_score_raw)

    modified_symbols = impact_report.get("modified_symbols", [])
    affected_components = impact_report.get("affected_components", [])
    recommended_tests = impact_report.get("recommended_tests", [])
    configuration_changes = impact_report.get("configuration_changes", [])
    file_changes = impact_report.get("file_changes", {})
    score_breakdown = impact_report.get("score_breakdown", {})

    # Detect breaking changes
    deleted_public = [
        s for s in modified_symbols
        if s.get("change_type") == "deleted" and s.get("is_public", True)
    ]
    sig_changed = [
        s for s in modified_symbols
        if s.get("signature_changed") and s.get("is_public", True)
    ]
    public_modified = [
        s for s in modified_symbols
        if s.get("change_type") == "modified" and s.get("is_public", True) and not s.get("signature_changed")
    ]

    num_affected = len(affected_components)
    max_depth = max([c.get("distance", 0) for c in affected_components] or [0])
    confirmed_tests = [t for t in recommended_tests if t.get("confidence") == "confirmed"]

    rules_evaluated: List[Dict[str, Any]] = []
    rules_triggered: List[Dict[str, Any]] = []

    has_failed = False
    has_warning = False

    for rule in rules:
        signal = rule.get("signal", "")
        rule_name = rule.get("name", signal)
        weight = float(rule.get("weight", 0.0))
        enabled = bool(rule.get("enabled", True))

        if not enabled:
            rules_evaluated.append({
                "signal": signal,
                "name": rule_name,
                "enabled": False,
                "status": "skipped",
                "explanation": "Rule disabled in active policy.",
            })
            continue

        triggered = False
        rule_severity = "INFO"
        rule_explanation = ""

        # 1. Public API & Breaking Changes
        if signal in ("public_api", "breaking_changes"):
            fail_on_breaking = rule.get("fail_on_breaking", True)
            if deleted_public:
                triggered = True
                rule_severity = "FAILED" if fail_on_breaking else "WARNING"
                names = ", ".join(f"'{s['name']}'" for s in deleted_public[:3])
                rule_explanation = (
                    f"Breaking Public API: Public symbol(s) {names} deleted; existing external or internal callers will fail."
                )
            elif sig_changed:
                triggered = True
                action = rule.get("action", "failed")
                rule_severity = "FAILED" if action.lower() == "failed" or fail_on_breaking else "WARNING"
                names = ", ".join(f"'{s['name']}'" for s in sig_changed[:3])
                rule_explanation = (
                    f"Public Interface Altered: Parameter signature changed for {names}; caller contracts broken."
                )
            elif public_modified and num_affected > 0:
                triggered = True
                rule_severity = "WARNING"
                names = ", ".join(f"'{s['name']}'" for s in public_modified[:3])
                rule_explanation = (
                    f"Public Symbol Modified: Implementation changed in public function(s) {names} with {num_affected} downstream caller(s)."
                )

        # 2. Downstream Blast Radius
        elif signal in ("affected_components", "blast_radius"):
            fail_thresh = int(rule.get("fail_threshold", 8))
            warn_thresh = int(rule.get("warn_threshold", 4))

            if num_affected >= fail_thresh:
                triggered = True
                rule_severity = "FAILED"
                rule_explanation = (
                    f"Large Blast Radius ({num_affected} components affected): exceeds policy failure threshold of {fail_thresh}."
                )
            elif num_affected >= warn_thresh or num_affected >= 1:
                triggered = True
                rule_severity = "WARNING" if num_affected >= warn_thresh else "INFO"
                rule_explanation = (
                    f"Downstream Blast Radius: {num_affected} downstream component(s) affected across repository."
                )

        # 3. Transitive Dependency Depth
        elif signal in ("dependency_depth", "transitive_depth"):
            fail_depth = int(rule.get("fail_threshold", 4))
            warn_depth = int(rule.get("warn_threshold", 2))

            if max_depth >= fail_depth:
                triggered = True
                rule_severity = "FAILED"
                rule_explanation = (
                    f"Deep Ripple Effect ({max_depth} hops): exceeds maximum allowable dependency depth of {fail_depth}."
                )
            elif max_depth >= warn_depth:
                triggered = True
                rule_severity = "WARNING"
                rule_explanation = (
                    f"Transitive Dependency Ripple: changes propagate across {max_depth} architectural dependency hops."
                )

        # 4. Critical Modules
        elif signal in ("critical_modules", "critical_path"):
            has_crit = score_breakdown.get("s_crit", 0) > 0
            if not has_crit:
                all_paths = [s.get("file_path", "") for s in modified_symbols] + [
                    c.get("file_path", "") for c in affected_components
                ]
                crit_keywords = ("core", "api", "auth", "models", "payment", "db", "security")
                has_crit = any(
                    any(kw in p.lower() for kw in crit_keywords) for p in all_paths if p
                )

            if has_crit:
                triggered = True
                action = rule.get("action", "warn").lower()
                rule_severity = "FAILED" if action in ("fail", "failed") else "WARNING"
                rule_explanation = (
                    "Critical Path Involvement: core/api/auth/models/payment/db/security modules touched or affected."
                )

        # 5. Verified Test Coverage Discount
        elif signal in ("test_coverage_discount", "test_coverage"):
            if confirmed_tests:
                # Coverage confirmed: positive contribution
                rules_evaluated.append({
                    "signal": signal,
                    "name": rule_name,
                    "enabled": True,
                    "status": "passed",
                    "explanation": f"Confirmed test coverage ({len(confirmed_tests)} test cases exercise affected paths).",
                })
                continue
            elif modified_symbols and not confirmed_tests:
                # No tests confirmed for modified symbols
                warn_on_missing = rule.get("warn_on_missing_tests", False)
                if warn_on_missing:
                    triggered = True
                    rule_severity = "WARNING"
                    rule_explanation = (
                        "Missing Test Coverage: No confirmed automated tests found exercising modified code symbols."
                    )

        # 6. Modified Symbols Baseline
        elif signal in ("modified_symbols", "symbols"):
            fail_syms = int(rule.get("fail_threshold", 25))
            num_mod = len(modified_symbols)
            if num_mod >= fail_syms:
                triggered = True
                rule_severity = "FAILED"
                rule_explanation = f"Symbol Modifications: {num_mod} symbols modified (exceeds threshold of {fail_syms})."
            elif num_mod > 0:
                triggered = True
                rule_severity = "INFO"
                rule_explanation = f"Symbol Modifications: {num_mod} code symbol(s) modified in PR."

        # 7. Generic Risk Score Gate
        elif signal in ("risk_score", "max_risk_score"):
            fail_score = float(rule.get("fail_threshold", 60.0))
            warn_score = float(rule.get("warn_threshold", 35.0))
            if risk_score_pts >= fail_score:
                triggered = True
                rule_severity = "FAILED"
                rule_explanation = f"Total Risk Score ({risk_score_pts:.1f} pts) exceeds failure threshold of {fail_score:.1f}."
            elif risk_score_pts >= warn_score:
                triggered = True
                rule_severity = "WARNING"
                rule_explanation = f"Total Risk Score ({risk_score_pts:.1f} pts) exceeds warning threshold of {warn_score:.1f}."

        # Record rule evaluation
        eval_item = {
            "signal": signal,
            "name": rule_name,
            "enabled": True,
            "status": "triggered" if triggered else "passed",
            "severity": rule_severity if triggered else "NONE",
            "weight": weight,
            "explanation": rule_explanation or "Rule condition not breached.",
        }
        rules_evaluated.append(eval_item)

        if triggered:
            rules_triggered.append(eval_item)
            if rule_severity == "FAILED":
                has_failed = True
            elif rule_severity == "WARNING":
                has_warning = True

    # High risk score fallback gate if not explicitly triggered by rules
    if risk_score_pts >= 60.0 and not has_failed:
        has_failed = True
        rules_triggered.append({
            "signal": "risk_score_threshold",
            "name": "Overall Risk Gate",
            "enabled": True,
            "status": "triggered",
            "severity": "FAILED",
            "weight": 0.0,
            "explanation": f"Overall calculated risk score ({risk_score_pts:.1f} pts) exceeds gate threshold (60.0 pts).",
        })
    elif risk_score_pts >= 35.0 and not has_failed and not has_warning:
        has_warning = True
        rules_triggered.append({
            "signal": "risk_score_threshold",
            "name": "Overall Risk Gate",
            "enabled": True,
            "status": "triggered",
            "severity": "WARNING",
            "weight": 0.0,
            "explanation": f"Overall calculated risk score ({risk_score_pts:.1f} pts) indicates moderate risk (>= 35.0 pts).",
        })

    # Resolve overall verdict
    if has_failed:
        overall_status = "FAILED"
        summary = (
            f"Policy Gate FAILED: {len(rules_triggered)} rule(s) triggered with blocking failures "
            f"(Risk Score: {risk_score_pts:.1f}/100)."
        )
    elif has_warning:
        overall_status = "WARNING"
        summary = (
            f"Policy Gate WARNING: {len(rules_triggered)} non-blocking rule(s) flagged "
            f"(Risk Score: {risk_score_pts:.1f}/100)."
        )
    else:
        overall_status = "PASSED"
        summary = (
            f"Policy Gate PASSED: All active policy checks satisfied "
            f"(Risk Score: {risk_score_pts:.1f}/100)."
        )

    return {
        "policy_id": policy_id,
        "policy_name": policy_name,
        "status": overall_status,
        "risk_score": round(risk_score_pts, 2),
        "rules_evaluated": rules_evaluated,
        "rules_triggered": rules_triggered,
        "summary": summary,
    }


def get_pr_analysis(
    repo_id: str,
    pr_number: int,
    db: Session,
    head_sha: Optional[str] = None,
) -> Optional[PullRequestAnalysis]:
    """Retrieve the latest or SHA-specific PullRequestAnalysis with repository isolation."""
    query = (
        db.query(PullRequestAnalysis)
        .filter(
            PullRequestAnalysis.repository_id == repo_id,
            PullRequestAnalysis.pr_number == pr_number,
        )
    )
    if head_sha:
        query = query.filter(PullRequestAnalysis.head_sha == head_sha)

    return query.order_by(PullRequestAnalysis.created_at.desc()).first()


def run_pr_analysis(
    repo_id: str,
    pr_number: int,
    db: Session,
    force: bool = False,
) -> PullRequestAnalysis:
    """Execute deterministic PR impact analysis and evaluate RiskPolicy gate.

    Args:
        repo_id: Repository ID in ChangeRadar.
        pr_number: Pull request number.
        db: SQLAlchemy database session.
        force: If True, rerun analysis even if a completed analysis for the same head_sha exists.

    Returns:
        PullRequestAnalysis: Persisted analysis record.
    """
    # 1. Verify Repository
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise RepositoryNotFoundError(repo_id)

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

    # 3. Ensure Git commits exist in local clone
    if not repo.local_path:
        raise ChangeRadarException(f"Repository '{repo.name}' has no local_path configured.")

    resolved_base, resolved_head = git_service.ensure_pr_commits(
        local_path=repo.local_path,
        pr_number=pr_number,
        base_sha=pr.base_sha,
        head_sha=pr.head_sha,
    )

    # Update PR record if commits were resolved or updated
    if pr.head_sha != resolved_head or pr.base_sha != resolved_base:
        pr.head_sha = resolved_head
        pr.base_sha = resolved_base
        db.commit()
        db.refresh(pr)

    # 4. Check for existing analysis for this head_sha to prevent duplicate work
    if not force:
        existing = (
            db.query(PullRequestAnalysis)
            .filter(
                PullRequestAnalysis.repository_id == repo_id,
                PullRequestAnalysis.pr_number == pr_number,
                PullRequestAnalysis.head_sha == resolved_head,
                PullRequestAnalysis.status == "completed",
            )
            .order_by(PullRequestAnalysis.created_at.desc())
            .first()
        )
        if existing:
            logger.info(
                "Reusing existing PR analysis for repo %s PR #%d (head=%s, policy=%s)",
                repo_id,
                pr_number,
                resolved_head[:8],
                existing.policy_status,
            )
            return existing

    # 5. Run deterministic static change analysis
    service = ChangeAnalysisService()

    # Validate commits exist in repository
    base_sha, head_sha = service.validate_and_resolve_commits(
        repo.local_path, resolved_base, resolved_head
    )

    # Extract git differences
    changes = service.get_git_changes(repo.local_path, base_sha, head_sha)

    # Detect AST symbol changes
    modified_symbols = service.detect_symbol_changes(
        repo.id, repo.local_path, base_sha, head_sha, changes, db
    )

    # Analyze caller graph and blast radius
    impact_report = service.analyze_impact(
        repo=repo,
        base_commit=base_sha,
        head_commit=head_sha,
        base_sha=base_sha,
        head_sha=head_sha,
        changes=changes,
        modified_symbols=modified_symbols,
        db=db,
    )

    # 6. Extract breaking changes and impact metrics
    file_changes = changes.get("file_changes", {})
    all_changed_files = list(
        set(
            file_changes.get("modified", [])
            + file_changes.get("added", [])
            + file_changes.get("deleted", [])
            + [r.get("new_path") for r in file_changes.get("renamed", []) if r.get("new_path")]
        )
    )

    affected_components = impact_report.get("affected_components", [])
    recommended_tests = impact_report.get("recommended_tests", [])

    breaking_changes = [
        {
            "name": s["name"],
            "file_path": s.get("file_path"),
            "change_type": s.get("change_type"),
            "is_public": s.get("is_public", True),
            "signature_changed": s.get("signature_changed", False),
            "reason": (
                f"Public symbol '{s['name']}' deleted"
                if s.get("change_type") == "deleted"
                else f"Public signature altered: {s.get('signature', s['name'])}"
            ),
        }
        for s in modified_symbols
        if (s.get("change_type") == "deleted" and s.get("is_public", True))
        or (s.get("signature_changed") and s.get("is_public", True))
    ]

    max_depth = max([c.get("distance", 0) for c in affected_components] or [0])

    # 7. Evaluate active RiskPolicy
    active_policy = db.query(RiskPolicy).filter(RiskPolicy.is_active == True).first()
    if not active_policy:
        _ensure_default_policy(db)
        active_policy = db.query(RiskPolicy).filter(RiskPolicy.is_active == True).first()

    policy_eval = evaluate_risk_policy(active_policy, impact_report)

    # 8. Build structured summaries
    raw_risk_score = impact_report.get("risk_score", 0.0)
    risk_score_pts = float(raw_risk_score * 100 if 0.0 < raw_risk_score <= 1.0 else raw_risk_score)

    impact_summary = {
        "changed_files_count": len(all_changed_files),
        "changed_files": all_changed_files,
        "modified_symbols_count": len(modified_symbols),
        "directly_affected_count": len([c for c in affected_components if c.get("distance") == 1]),
        "indirectly_affected_count": len([c for c in affected_components if c.get("distance", 0) > 1]),
        "total_blast_radius": len(affected_components),
        "max_dependency_depth": max_depth,
        "breaking_changes_count": len(breaking_changes),
        "breaking_changes": breaking_changes,
        "recommended_tests_count": len(recommended_tests),
        "overall_risk": impact_report.get("overall_risk", "low"),
        "risk_score": round(risk_score_pts, 2),
    }

    details = {
        "modified_symbols": modified_symbols,
        "affected_components": affected_components,
        "recommended_tests": recommended_tests,
        "configuration_changes": impact_report.get("configuration_changes", []),
        "risk_factors": impact_report.get("risk_factors", []),
        "summary_explanation": impact_report.get("summary_explanation", ""),
        "score_breakdown": impact_report.get("score_breakdown", {}),
        "suggested_verifications": impact_report.get("suggested_verifications", []),
    }

    # 9. Persist analysis record
    now = datetime.utcnow()
    analysis = PullRequestAnalysis(
        repository_id=repo.id,
        pull_request_id=pr.id,
        pr_number=pr_number,
        base_sha=base_sha,
        head_sha=head_sha,
        status="completed",
        overall_risk=impact_report.get("overall_risk", "low"),
        risk_score=round(risk_score_pts, 2),
        policy_status=policy_eval["status"],
        policy_evaluation=policy_eval,
        impact_summary=impact_summary,
        details=details,
        created_at=now,
        completed_at=now,
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    logger.info(
        "Completed PR analysis for repo %s PR #%d (head=%s, policy=%s, risk=%.1f)",
        repo.name,
        pr_number,
        head_sha[:8],
        analysis.policy_status,
        analysis.risk_score,
    )

    return analysis
