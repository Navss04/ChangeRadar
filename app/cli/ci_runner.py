"""ChangeRadar Standalone CI Runner (Phase 19.6).

Executes deterministic code-change impact analysis and RiskPolicy evaluation
directly in CI/CD pipelines (such as GitHub Actions) without requiring a running server.

Strictly zero Gemini, LLM, or external AI dependencies.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import git
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base
from app.models.pull_request import PullRequest
from app.models.pull_request_analysis import PullRequestAnalysis
from app.models.repository import Repository
from app.services import (
    git_service,
    indexer_service,
    pr_analysis_service,
    pr_publishing_service,
)
from app.services.change_analysis_service import ChangeAnalysisService
from app.services.github_auth import TokenAuthProvider
from app.services.github_client import GitHubClient

logger = logging.getLogger("changeradar.ci")

# Stable Process Exit Codes
EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_ERROR = 2
EXIT_INVALID_ARGS = 3


def redact_secrets(text: str, secret: Optional[str] = None) -> str:
    """Mask tokens and sensitive credentials from log and console output."""
    if not text:
        return ""
    result = text
    if secret and len(secret) >= 4:
        result = result.replace(secret, "***REDACTED***")
    result = re.sub(r"ghp_[A-Za-z0-9_]{10,}", "***REDACTED***", result)
    result = re.sub(r"github_pat_[A-Za-z0-9_]{10,}", "***REDACTED***", result)
    return result


def build_parser() -> argparse.ArgumentParser:
    """Construct CLI argument parser for standalone CI execution."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.ci_runner",
        description="ChangeRadar Standalone CI Runner: Deterministic code-change impact analysis and policy gates.",
    )
    parser.add_argument(
        "--repo-path",
        default=".",
        help="Path to checked out Git repository (default: current working directory).",
    )
    parser.add_argument(
        "--base-sha",
        "--base-ref",
        dest="base_sha",
        required=True,
        help="Base commit SHA or branch ref to compare against (e.g. main, origin/main, HEAD~1).",
    )
    parser.add_argument(
        "--head-sha",
        "--head-ref",
        dest="head_sha",
        default="HEAD",
        help="Head commit SHA or branch ref to analyze (default: HEAD).",
    )
    parser.add_argument(
        "--risk-threshold",
        type=float,
        default=None,
        help="Numeric risk score threshold (0.0 - 100.0). If risk score is >= this threshold, the policy gate fails.",
    )
    parser.add_argument(
        "--github-token",
        default=None,
        help="GitHub token for optional PR comment and commit status publishing (or set GITHUB_TOKEN env var).",
    )
    parser.add_argument(
        "--github-repository",
        default=None,
        help="Repository coordinates (owner/name) on GitHub (or set GITHUB_REPOSITORY env var).",
    )
    parser.add_argument(
        "--pr-number",
        type=int,
        default=None,
        help="Pull Request number for publishing PR comments.",
    )
    parser.add_argument(
        "--fail-on",
        choices=["FAILED", "WARNING", "NEVER"],
        default="FAILED",
        help="Policy gate failure threshold: FAILED (default: only FAILED blocks CI), WARNING (fail on warnings), or NEVER.",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        default=False,
        help="Publish analysis summary comment and commit status check to GitHub.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Path to write output file (or '-' for stdout). Format determined by --format or extension.",
    )
    parser.add_argument(
        "--format",
        choices=["json", "markdown"],
        default="json",
        help="Output format when writing to --output (default: json).",
    )
    parser.add_argument(
        "--output-json",
        default=None,
        help="Optional explicit file path to save structured JSON report.",
    )
    parser.add_argument(
        "--output-markdown",
        default=None,
        help="Optional explicit file path to save Markdown summary.",
    )
    parser.add_argument(
        "--db-path",
        default=None,
        help="Optional SQLite database path (default: ephemeral in-memory/temp database, isolating developer DB).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        default=False,
        help="Suppress informational console output.",
    )
    return parser


def run_ci_analysis(
    repo_path: str = ".",
    base_sha: str = "",
    head_sha: str = "HEAD",
    base_ref: Optional[str] = None,
    head_ref: Optional[str] = None,
    risk_threshold: Optional[float] = None,
    github_token: Optional[str] = None,
    github_repository: Optional[str] = None,
    pr_number: Optional[int] = None,
    fail_on: str = "FAILED",
    publish: bool = False,
    output_json: Optional[str] = None,
    output_markdown: Optional[str] = None,
    db_path: Optional[str] = None,
    client: Optional[GitHubClient] = None,
    quiet: bool = False,
) -> Tuple[int, Dict[str, Any]]:
    """Execute complete deterministic CI impact analysis pipeline.

    Returns:
        tuple[int, dict]: (exit_code, report_dict)
    """
    if not base_sha and base_ref:
        base_sha = base_ref
    if (not head_sha or head_sha == "HEAD") and head_ref:
        head_sha = head_ref

    token_to_redact = github_token or os.environ.get("GITHUB_TOKEN")

    def _log(msg: str) -> None:
        if not quiet:
            print(redact_secrets(msg, token_to_redact))

    _log("🛰️ ChangeRadar CI Runner: Initializing deterministic impact analysis...")

    # 1. Validate Repository Path
    norm_repo_path = os.path.abspath(repo_path)
    if not os.path.exists(norm_repo_path):
        _log(f"Error: Repository path '{repo_path}' does not exist.")
        return EXIT_INVALID_ARGS, {"error": f"Repository path '{repo_path}' does not exist."}

    try:
        git_repo = git.Repo(norm_repo_path)
    except Exception as exc:
        _log(f"Error: '{repo_path}' is not a valid Git repository: {exc}")
        return EXIT_INVALID_ARGS, {"error": f"Invalid Git repository: {exc}"}

    # 2. Check for Shallow Clone and Validate Commits
    is_shallow = False
    try:
        is_shallow = git_repo.git.rev_parse("--is-shallow-repository") == "true"
    except Exception:
        pass

    # Resolve Base SHA
    try:
        resolved_base = git_repo.git.rev_parse(f"{base_sha}^{{commit}}").strip()
    except Exception as exc:
        is_shallow = False
        try:
            is_shallow = git_repo.git.rev_parse("--is-shallow-repository").strip().lower() == "true"
        except Exception:
            pass
        err_detail = (
            f"Base commit '{base_sha}' not found in repository. "
            + ("Repository is a shallow clone; please configure 'fetch-depth: 0' in actions/checkout." if is_shallow else "")
        )
        _log(f"Error: {err_detail}")
        return EXIT_ERROR, {"error": err_detail, "exception": str(exc), "is_shallow": is_shallow}

    # Resolve Head SHA
    try:
        resolved_head = git_repo.git.rev_parse(f"{head_sha}^{{commit}}").strip()
    except Exception as exc:
        _log(f"Error: Head commit '{head_sha}' not found in repository: {exc}")
        return EXIT_ERROR, {"error": f"Head commit '{head_sha}' not found: {exc}"}

    _log(f"Comparing base: {resolved_base[:8]} -> head: {resolved_head[:8]}")

    # 3. Setup Isolated Ephemeral Database
    temp_dir: Optional[str] = None
    if db_path:
        db_url = f"sqlite:///{os.path.abspath(db_path)}"
    else:
        temp_dir = tempfile.mkdtemp(prefix="changeradar_ci_db_")
        db_file = os.path.join(temp_dir, "ci_isolated.db").replace("\\", "/")
        db_url = f"sqlite:///{db_file}"

    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionClass = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db: Session = SessionClass()

    try:
        # 4. Create Ephemeral Repository Record & Index AST/Dependency Graph
        repo_name = os.path.basename(norm_repo_path)
        resolved_owner = "ci-runner"
        if github_repository and "/" in github_repository:
            resolved_owner, repo_name = github_repository.split("/", 1)
        elif os.environ.get("GITHUB_REPOSITORY") and "/" in os.environ.get("GITHUB_REPOSITORY", ""):
            resolved_owner, repo_name = os.environ["GITHUB_REPOSITORY"].split("/", 1)

        repo_record = Repository(
            id=str(uuid.uuid4()),
            name=repo_name,
            owner=resolved_owner,
            url=norm_repo_path,
            local_path=norm_repo_path,
            branch="HEAD",
            status="pending",
        )
        db.add(repo_record)
        db.commit()
        db.refresh(repo_record)

        _log("Scanning repository symbols and constructing caller dependency graph...")
        # Index repository without heavy ML embeddings (instantaneous & 100% deterministic)
        indexer_service.index_repository(repo_record.id, db=db, skip_embeddings=True)

        # 5. Execute Deterministic Change Impact Analysis
        cas = ChangeAnalysisService()
        changes = cas.get_git_changes(norm_repo_path, resolved_base, resolved_head)
        modified_symbols = cas.detect_symbol_changes(
            repo_record.id, norm_repo_path, resolved_base, resolved_head, changes, db
        )
        impact_report = cas.analyze_impact(
            repo=repo_record,
            base_commit=resolved_base,
            head_commit=resolved_head,
            base_sha=resolved_base,
            head_sha=resolved_head,
            changes=changes,
            modified_symbols=modified_symbols,
            db=db,
        )

        # 6. Detect Breaking API Changes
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

        # 7. Evaluate Policy Gate Verdict
        policy_eval = pr_analysis_service.evaluate_risk_policy(None, impact_report)
        verdict = policy_eval["status"]  # PASSED, WARNING, FAILED
        risk_score = policy_eval["risk_score"]

        # Evaluate explicit numeric risk threshold (if configured)
        if risk_threshold is not None:
            if risk_score >= risk_threshold:
                verdict = "FAILED"
                policy_eval["status"] = "FAILED"
                threshold_rule = {
                    "rule": "risk_threshold",
                    "severity": "FAILED",
                    "name": "Configured Risk Threshold Exceeded",
                    "details": f"Evaluated risk score {risk_score:.1f} meets or exceeds configured threshold of {risk_threshold:.1f} (0-100 pts)",
                }
                policy_eval["rules_triggered"].append(threshold_rule)
                summary_prefix = policy_eval.get("summary", "")
                policy_eval["summary"] = (
                    f"{summary_prefix} | BLOCKED: Risk score {risk_score:.1f} >= {risk_threshold:.1f} threshold"
                ).strip(" |")

        # 8. Create Ephemeral PR & Analysis Records for Optional Publishing
        now = datetime.utcnow()
        effective_pr_num = pr_number or int(os.environ.get("PR_NUMBER", 0)) or 1
        pr_record = PullRequest(
            id=str(uuid.uuid4()),
            repository_id=repo_record.id,
            pr_number=effective_pr_num,
            title=f"CI Impact Run ({resolved_head[:8]})",
            author="ci-runner",
            state="open",
            base_branch="main",
            base_sha=resolved_base,
            head_branch="head",
            head_sha=resolved_head,
        )
        db.add(pr_record)
        db.commit()

        analysis_record = PullRequestAnalysis(
            id=str(uuid.uuid4()),
            repository_id=repo_record.id,
            pull_request_id=pr_record.id,
            pr_number=effective_pr_num,
            base_sha=resolved_base,
            head_sha=resolved_head,
            status="completed",
            overall_risk=impact_report.get("overall_risk", "low"),
            risk_score=risk_score,
            policy_status=verdict,
            policy_evaluation=policy_eval,
            impact_summary={
                "changed_files_count": len(all_changed_files),
                "changed_files": all_changed_files,
                "modified_symbols_count": len(modified_symbols),
                "directly_affected_count": len([c for c in affected_components if c.get("distance") == 1]),
                "indirectly_affected_count": len([c for c in affected_components if c.get("distance", 0) > 1]),
                "total_blast_radius": len(affected_components),
                "max_dependency_depth": max([c.get("distance", 0) for c in affected_components] or [0]),
                "breaking_changes_count": len(breaking_changes),
                "breaking_changes": breaking_changes,
                "recommended_tests_count": len(recommended_tests),
            },
            details={
                "modified_symbols": modified_symbols,
                "affected_components": affected_components,
                "recommended_tests": recommended_tests,
                "suggested_verifications": impact_report.get("suggested_verifications", []),
            },
            created_at=now,
            completed_at=now,
        )
        db.add(analysis_record)
        db.commit()

        # 9. Optional GitHub Publishing (PR comment + Commit Status)
        publishing_result: Optional[Dict[str, Any]] = None
        if publish:
            token = github_token or os.environ.get("GITHUB_TOKEN")
            repo_coord = github_repository or os.environ.get("GITHUB_REPOSITORY")
            if token and repo_coord:
                if not client:
                    client = GitHubClient(auth_provider=TokenAuthProvider(token))
                try:
                    publishing_result = pr_publishing_service.publish_pr_analysis(
                        repo_id=repo_record.id,
                        pr_number=effective_pr_num,
                        db=db,
                        client=client,
                    )
                    _log(f"GitHub publishing outcome: {publishing_result.get('overall_status')}")
                except Exception as pub_exc:
                    err_msg = f"GitHub publishing failed: {pub_exc}"
                    _log(f"Warning: {err_msg}")
                    publishing_result = {"error": err_msg, "overall_status": "failed"}
            else:
                _log("Warning: --publish requested but GITHUB_TOKEN or GITHUB_REPOSITORY is missing. Skipping publishing.")
                publishing_result = {"skipped": True, "reason": "Missing credentials or repository coordinates"}

        # 10. Generate Reports (JSON and Markdown)
        markdown_summary = pr_publishing_service.format_pr_analysis_comment(
            analysis_record, repo_record, pr_record
        )

        final_report: Dict[str, Any] = {
            "verdict": verdict,
            "risk_score": risk_score,
            "risk_threshold": risk_threshold,
            "overall_risk": impact_report.get("overall_risk", "low"),
            "base_sha": resolved_base,
            "head_sha": resolved_head,
            "changed_files_count": len(all_changed_files),
            "changed_files": all_changed_files,
            "modified_symbols_count": len(modified_symbols),
            "directly_affected_count": len([c for c in affected_components if c.get("distance") == 1]),
            "total_blast_radius": len(affected_components),
            "max_dependency_depth": max([c.get("distance", 0) for c in affected_components] or [0]),
            "breaking_changes_count": len(breaking_changes),
            "breaking_changes": breaking_changes,
            "recommended_tests_count": len(recommended_tests),
            "policy_evaluation": policy_eval,
            "publishing": publishing_result,
            "analyzed_at": now.isoformat(),
        }

        # Write Markdown Report if requested
        if output_markdown:
            os.makedirs(os.path.dirname(os.path.abspath(output_markdown)) or ".", exist_ok=True)
            with open(output_markdown, "w", encoding="utf-8") as f:
                f.write(markdown_summary)
            _log(f"Saved Markdown summary to: {output_markdown}")

        # Write to $GITHUB_STEP_SUMMARY if set (e.g. in GitHub Actions)
        github_step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if github_step_summary:
            try:
                already_written = False
                if os.path.isfile(github_step_summary):
                    with open(github_step_summary, "r", encoding="utf-8", errors="ignore") as f_check:
                        if "<!-- ChangeRadar Analysis -->" in f_check.read():
                            already_written = True
                if not already_written:
                    with open(github_step_summary, "a", encoding="utf-8") as gss:
                        gss.write(markdown_summary + "\n")
                    _log("Appended Markdown summary to $GITHUB_STEP_SUMMARY")
            except Exception as gss_exc:
                _log(f"Warning: Failed to append to $GITHUB_STEP_SUMMARY: {gss_exc}")

        # Write JSON Report if requested
        if output_json:
            os.makedirs(os.path.dirname(os.path.abspath(output_json)) or ".", exist_ok=True)
            with open(output_json, "w", encoding="utf-8") as f:
                json.dump(final_report, f, indent=2)
            _log(f"Saved JSON report to: {output_json}")

        # Print human-readable summary
        _log("\n" + "=" * 60)
        _log(f"  ChangeRadar Policy Verdict: {verdict}")
        _log(f"  Risk Score: {risk_score:.1f} / 100 ({impact_report.get('overall_risk', 'low').upper()})")
        if risk_threshold is not None:
            _log(f"  Configured Risk Threshold: {risk_threshold:.1f}")
        _log(f"  Changed Files: {len(all_changed_files)} | Modified Symbols: {len(modified_symbols)}")
        _log(f"  Downstream Blast Radius: {len(affected_components)} component(s)")
        _log(f"  Breaking API Changes: {len(breaking_changes)}")
        _log(f"  Summary: {policy_eval.get('summary')}")
        _log("=" * 60 + "\n")

        # GitHub Actions annotation commands
        if os.environ.get("GITHUB_ACTIONS") == "true":
            if verdict == "FAILED":
                print(f"::error title=ChangeRadar Policy Gate::Verdict: FAILED (Risk: {risk_score:.1f}/100, Blast radius: {len(affected_components)}, Breaking changes: {len(breaking_changes)})")
            elif verdict == "WARNING":
                print(f"::warning title=ChangeRadar Policy Gate::Verdict: WARNING (Risk: {risk_score:.1f}/100, Blast radius: {len(affected_components)})")
            else:
                print(f"::notice title=ChangeRadar Policy Gate::Verdict: PASSED (Risk: {risk_score:.1f}/100, Blast radius: {len(affected_components)})")

        # 11. Determine Process Exit Code
        clean_fail_on = (fail_on or "FAILED").upper().strip()
        if clean_fail_on == "NEVER":
            exit_code = EXIT_PASSED
        elif verdict == "FAILED":
            exit_code = EXIT_FAILED
        elif verdict == "WARNING":
            exit_code = EXIT_FAILED if clean_fail_on == "WARNING" else EXIT_PASSED
        else:
            exit_code = EXIT_PASSED

        return exit_code, final_report

    except Exception as exc:
        err_msg = f"Fatal analysis error: {exc}"
        _log(f"Error: {err_msg}")
        return EXIT_ERROR, {"error": err_msg, "exception": str(exc)}

    finally:
        db.close()
        engine.dispose()
        if temp_dir and os.path.exists(temp_dir):
            try:
                shutil.rmtree(temp_dir)
            except Exception:
                pass


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint for standalone ChangeRadar CI execution."""
    parser = build_parser()
    args = parser.parse_args(argv)

    resolved_json = args.output_json
    resolved_markdown = args.output_markdown

    if args.output:
        if args.output == "-":
            # stdout handled separately
            pass
        elif args.format == "markdown" or args.output.endswith(".md"):
            resolved_markdown = args.output
        else:
            resolved_json = args.output

    exit_code, report = run_ci_analysis(
        repo_path=args.repo_path,
        base_sha=args.base_sha,
        head_sha=args.head_sha,
        risk_threshold=args.risk_threshold,
        github_token=args.github_token,
        github_repository=args.github_repository,
        pr_number=args.pr_number,
        fail_on=args.fail_on,
        publish=args.publish,
        output_json=resolved_json,
        output_markdown=resolved_markdown,
        db_path=args.db_path,
        quiet=args.quiet,
    )

    if args.output == "-":
        if args.format == "markdown" and "verdict" in report:
            print(pr_publishing_service.format_pr_analysis_comment(None, None, None))
        else:
            print(json.dumps(report, indent=2))

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
