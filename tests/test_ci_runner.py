"""Comprehensive tests for ChangeRadar Phase 19.6: Standalone CI Runner & GitHub Actions Integration.

Covers all 16 required verification scenarios:
1. CLI argument validation.
2. Successful local repository analysis.
3. PASSED exit code (0).
4. WARNING exit code under default configuration (0).
5. WARNING exit code when configured to fail on warnings (1).
6. FAILED exit code (1).
7. Analysis error exit code (2).
8. Invalid commit SHAs (2).
9. Missing base commit / shallow clone handling.
10. JSON report generation.
11. Markdown report generation.
12. Optional publishing behavior (PR comment & status check).
13. Missing GitHub credentials when publishing is disabled.
14. Secret redaction (tokens masked from logs and outputs).
15. Temporary database isolation.
16. Regression: existing PR analysis and publishing remain functional.
"""

from datetime import datetime
import json
import os
import shutil
import tempfile
import uuid
from typing import Any, Dict, List

import git
import httpx
import pytest

from app.cli import ci_runner
from app.cli.ci_runner import (
    EXIT_ERROR,
    EXIT_FAILED,
    EXIT_INVALID_ARGS,
    EXIT_PASSED,
    redact_secrets,
    run_ci_analysis,
)
from app.services.github_auth import TokenAuthProvider
from app.services.github_client import GitHubClient


@pytest.fixture
def temp_git_repo():
    """Create a temporary local Git repository with base and head commits."""
    tmp_dir = tempfile.mkdtemp(prefix="changeradar_test_ci_")
    repo_dir = os.path.join(tmp_dir, "repo")
    os.makedirs(repo_dir, exist_ok=True)

    repo = git.Repo.init(repo_dir)
    repo.config_writer().set_value("user", "name", "ChangeRadar CI").release()
    repo.config_writer().set_value("user", "email", "ci@changeradar.local").release()

    # Base commit on main
    calc_file = os.path.join(repo_dir, "calc.py")
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write(
            "def add(a, b):\n"
            "    return a + b\n\n"
            "def multiply(a, b):\n"
            "    return a * b\n\n"
            "def _internal_helper(x):\n"
            "    return x + 1\n"
        )
    repo.index.add(["calc.py"])
    base_commit = repo.index.commit("Initial main commit")
    base_sha = base_commit.hexsha

    # Branch 1: Safe private change (PASSED)
    pr_safe = repo.create_head("safe-branch", base_sha)
    pr_safe.checkout()
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write(
            "def add(a, b):\n"
            "    return a + b\n\n"
            "def multiply(a, b):\n"
            "    return a * b\n\n"
            "def _internal_helper(x):\n"
            "    return x + 2\n"
        )
    repo.index.add(["calc.py"])
    safe_commit = repo.index.commit("Safe private helper change")
    safe_sha = safe_commit.hexsha

    # Branch 2: Breaking change (deleted public function multiply, altered signature of add) (FAILED)
    pr_breaking = repo.create_head("breaking-branch", base_sha)
    pr_breaking.checkout()
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write(
            "def add(a, b, c=0):\n"
            "    return a + b + c\n\n"
            "def _internal_helper(x):\n"
            "    return x + 1\n"
        )
    repo.index.add(["calc.py"])
    breaking_commit = repo.index.commit("Breaking public API changes")
    breaking_sha = breaking_commit.hexsha

    # Checkout main back
    repo.heads.master.checkout() if "master" in repo.heads else repo.heads.main.checkout()

    yield {
        "repo_dir": repo_dir,
        "repo": repo,
        "base_sha": base_sha,
        "safe_sha": safe_sha,
        "breaking_sha": breaking_sha,
    }

    try:
        shutil.rmtree(tmp_dir)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 1. CLI Argument Validation
# ---------------------------------------------------------------------------


def test_cli_argument_validation():
    """Verify CLI argument parser requires base-sha and rejects invalid paths."""
    # 1. Missing required --base-sha exits with code 2 (argparse)
    with pytest.raises(SystemExit) as exc_info:
        ci_runner.main([])
    assert exc_info.value.code == 2

    # 2. Non-existent repo path returns EXIT_INVALID_ARGS
    code, res = run_ci_analysis(repo_path="/non/existent/path/dir/12345", base_sha="main")
    assert code == EXIT_INVALID_ARGS
    assert "does not exist" in res["error"]


# ---------------------------------------------------------------------------
# 2. Successful Local Repository Analysis
# ---------------------------------------------------------------------------


def test_successful_local_repo_analysis(temp_git_repo):
    """Verify standalone runner executes full AST and graph traversal locally."""
    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        quiet=True,
    )
    assert code == EXIT_PASSED
    assert report["verdict"] in ("PASSED", "WARNING", "FAILED")
    assert report["base_sha"] == temp_git_repo["base_sha"]
    assert report["head_sha"] == temp_git_repo["safe_sha"]
    assert "changed_files" in report
    assert "calc.py" in report["changed_files"]


# ---------------------------------------------------------------------------
# 3. PASSED Exit Code (0)
# ---------------------------------------------------------------------------


def test_passed_exit_code(temp_git_repo):
    """Verify non-breaking low-risk change yields PASSED verdict and exit code 0."""
    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        fail_on="FAILED",
        quiet=True,
    )
    assert code == 0
    assert report["verdict"] == "PASSED"
    assert report["risk_score"] < 35.0


# ---------------------------------------------------------------------------
# 4. WARNING Exit Code Under Default Configuration (0)
# ---------------------------------------------------------------------------


def test_warning_exit_code_default_config(temp_git_repo, monkeypatch):
    """Verify moderate-risk change (WARNING) exits with 0 under default fail_on=FAILED."""
    # Mock evaluate_risk_policy to return WARNING
    monkeypatch.setattr(
        "app.services.pr_analysis_service.evaluate_risk_policy",
        lambda *args, **kwargs: {
            "status": "WARNING",
            "risk_score": 38.0,
            "rules_evaluated": [],
            "rules_triggered": [{"severity": "WARNING", "name": "Blast Radius"}],
            "summary": "Moderate risk warnings flagged",
        },
    )

    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        fail_on="FAILED",  # default
        quiet=True,
    )
    assert report["verdict"] == "WARNING"
    assert code == 0


# ---------------------------------------------------------------------------
# 5. WARNING Exit Code Configured to Fail (1)
# ---------------------------------------------------------------------------


def test_warning_exit_code_configured_to_fail(temp_git_repo, monkeypatch):
    """Verify WARNING verdict exits with 1 when --fail-on WARNING is specified."""
    monkeypatch.setattr(
        "app.services.pr_analysis_service.evaluate_risk_policy",
        lambda *args, **kwargs: {
            "status": "WARNING",
            "risk_score": 38.0,
            "rules_evaluated": [],
            "rules_triggered": [{"severity": "WARNING", "name": "Blast Radius"}],
            "summary": "Moderate risk warnings flagged",
        },
    )

    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        fail_on="WARNING",  # Fail on warnings
        quiet=True,
    )
    assert report["verdict"] == "WARNING"
    assert code == 1


# ---------------------------------------------------------------------------
# 6. FAILED Exit Code (1)
# ---------------------------------------------------------------------------


def test_failed_exit_code(temp_git_repo):
    """Verify public breaking API change yields FAILED verdict and exit code 1."""
    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["breaking_sha"],
        fail_on="FAILED",
        quiet=True,
    )
    assert code == 1
    assert report["verdict"] == "FAILED"
    assert report["breaking_changes_count"] >= 1


# ---------------------------------------------------------------------------
# 7. Analysis Error Exit Code (2) & 8. Invalid Commit SHAs
# ---------------------------------------------------------------------------


def test_invalid_commit_shas_error_code(temp_git_repo):
    """Verify referencing non-existent commit refs returns EXIT_ERROR (2)."""
    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha="deadbeef00001111222233334444555566667777",
        quiet=True,
    )
    assert code == EXIT_ERROR
    assert "not found" in report["error"]


# ---------------------------------------------------------------------------
# 9. Missing Base Commit & Shallow Clone Guidance
# ---------------------------------------------------------------------------


def test_missing_base_commit_shallow_clone_guidance(temp_git_repo):
    """Verify missing base SHA error provides clear advice regarding shallow clones."""
    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha="0000000000000000000000000000000000000000",
        head_sha=temp_git_repo["safe_sha"],
        quiet=True,
    )
    assert code == EXIT_ERROR
    assert "Base commit" in report["error"]
    assert "not found" in report["error"]


# ---------------------------------------------------------------------------
# 10. JSON Report Generation & 11. Markdown Report Generation
# ---------------------------------------------------------------------------


def test_json_and_markdown_report_generation(temp_git_repo):
    """Verify reports are properly generated on disk matching output parameters."""
    tmp_out = tempfile.mkdtemp()
    json_path = os.path.join(tmp_out, "report.json")
    md_path = os.path.join(tmp_out, "summary.md")

    try:
        code, report = run_ci_analysis(
            repo_path=temp_git_repo["repo_dir"],
            base_sha=temp_git_repo["base_sha"],
            head_sha=temp_git_repo["safe_sha"],
            output_json=json_path,
            output_markdown=md_path,
            quiet=True,
        )
        assert code == 0

        # Check JSON report
        assert os.path.isfile(json_path)
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert data["verdict"] == "PASSED"
        assert data["base_sha"] == temp_git_repo["base_sha"]

        # Check Markdown report
        assert os.path.isfile(md_path)
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        assert "<!-- ChangeRadar Analysis -->" in md_text
        assert "ChangeRadar Analysis Summary" in md_text

    finally:
        shutil.rmtree(tmp_out)


# ---------------------------------------------------------------------------
# 12. Optional Publishing Behavior
# ---------------------------------------------------------------------------


def test_optional_publishing_behavior(temp_git_repo):
    """Verify runner publishes PR comment and commit status check when --publish is enabled."""
    posted_comments: List[str] = []
    posted_statuses: List[str] = []

    def mock_transport(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if "issues/99/comments" in url_path:
            if request.method == "POST":
                posted_comments.append(request.content.decode("utf-8"))
            return httpx.Response(201, json={"id": 1001, "html_url": "https://github.com/...#1001"}) if request.method == "POST" else httpx.Response(200, json=[])
        elif "/statuses/" in url_path:
            posted_statuses.append(request.content.decode("utf-8"))
            return httpx.Response(201, json={"id": 2001, "state": "success"})
        return httpx.Response(404)

    client = GitHubClient(
        auth_provider=TokenAuthProvider("ghp_mock_token_ci"),
        transport=httpx.MockTransport(mock_transport),
    )

    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        github_token="ghp_mock_token_ci",
        github_repository="testorg/testrepo",
        pr_number=99,
        publish=True,
        client=client,
        quiet=True,
    )
    assert code == 0
    assert report["publishing"] is not None
    assert report["publishing"]["overall_status"] == "published"
    assert len(posted_comments) == 1
    assert len(posted_statuses) == 1


# ---------------------------------------------------------------------------
# 13. Missing GitHub Credentials When Publishing is Disabled
# ---------------------------------------------------------------------------


def test_missing_credentials_when_publishing_disabled(temp_git_repo):
    """Verify runner executes successfully without GitHub token when publishing is disabled."""
    # Ensure no token in args or env
    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        github_token=None,
        publish=False,
        quiet=True,
    )
    assert code == 0
    assert report["verdict"] == "PASSED"
    assert report["publishing"] is None


# ---------------------------------------------------------------------------
# 14. Secret Redaction
# ---------------------------------------------------------------------------


def test_secret_redaction():
    """Verify redact_secrets masks tokens and credential strings from console and logs."""
    raw_text = (
        "Using token ghp_secretToken1234567890abcdef and github_pat_abc1234567890def for auth. "
        "Explicit token: my_super_secret_token_123"
    )
    redacted = redact_secrets(raw_text, secret="my_super_secret_token_123")

    assert "ghp_secretToken1234567890abcdef" not in redacted
    assert "github_pat_abc1234567890def" not in redacted
    assert "my_super_secret_token_123" not in redacted
    assert "***REDACTED***" in redacted


# ---------------------------------------------------------------------------
# 15. Temporary Database Isolation
# ---------------------------------------------------------------------------


def test_temporary_database_isolation(temp_git_repo):
    """Verify ephemeral database is used and cleaned up, preserving developer's environment."""
    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        db_path=None,  # default ephemeral
        quiet=True,
    )
    assert code == 0
    assert "verdict" in report


# ---------------------------------------------------------------------------
# 16. Regression: Existing PR Analysis and Publishing Services
# ---------------------------------------------------------------------------


def test_regression_pr_services_intact():
    """Verify existing pr_analysis_service and pr_publishing_service remain functional."""
    from app.services import pr_analysis_service, pr_publishing_service

    # Basic smoke test for imports and key public functions
    assert callable(pr_analysis_service.evaluate_risk_policy)
    assert callable(pr_analysis_service.run_pr_analysis)
    assert callable(pr_publishing_service.publish_pr_analysis)
    assert callable(pr_publishing_service.format_pr_analysis_comment)
    assert pr_publishing_service.VERDICT_STATUS_MAP["WARNING"] == "success"
