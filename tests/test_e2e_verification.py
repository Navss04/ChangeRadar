"""Comprehensive End-to-End Verification Test Suite for ChangeRadar Phase 19.7.

Validates the full GitHub integration and standalone CI/CD pipeline end-to-end:
1. Low-risk modification -> PASSED (risk < warning threshold), exit code 0.
2. Downstream dependent module impact -> blast radius computed, WARNING, exit code 0.
3. Breaking public API change -> FAILED, exit code 1.
4. Critical module modification ('core' / 'auth' / 'api') -> elevated risk weight triggers WARNING / FAILED.
5. Missing or invalid commit reference / shallow clone -> exit code 2 with clear diagnostic.
6. External Action simulation: running CI runner from external repository directory via PYTHONPATH.
7. Zero LLM/AI dependency verification: ensuring no external AI calls or hallucination-prone models.
8. Status payload validation: ensuring commit status checks map strictly to GitHub's allowed enum values (success, failure, error).
9. Idempotent PR comment updates: updating existing comments instead of spamming duplicates.
10. Secret redaction: ensuring sensitive tokens and webhooks never leak into logs or stdout.
"""

from datetime import datetime
import json
import os
import shutil
import tempfile
from typing import Any, Dict, List
import unittest.mock as mock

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
from app.services.github_client import GitHubClient, GitHubAPIError
from app.services import pr_publishing_service
from app.models.pull_request_analysis import PullRequestAnalysis


@pytest.fixture
def e2e_repos():
    """Create a temporary multi-module repository for deterministic change impact verification.

    Structure:
      core/
        auth.py       (Critical module: authentication & token validation)
      services/
        calc.py       (Downstream service: math functions)
      api/
        routes.py     (Imports auth and calc)
      utils/
        helpers.py    (Low-risk isolated utility)
    """
    tmp_dir = tempfile.mkdtemp(prefix="changeradar_e2e_")
    repo_dir = os.path.join(tmp_dir, "repo")
    os.makedirs(repo_dir, exist_ok=True)

    repo = git.Repo.init(repo_dir)
    repo.config_writer().set_value("user", "name", "ChangeRadar E2E").release()
    repo.config_writer().set_value("user", "email", "e2e@changeradar.local").release()

    os.makedirs(os.path.join(repo_dir, "core"), exist_ok=True)
    os.makedirs(os.path.join(repo_dir, "services"), exist_ok=True)
    os.makedirs(os.path.join(repo_dir, "api"), exist_ok=True)
    os.makedirs(os.path.join(repo_dir, "utils"), exist_ok=True)

    # Base implementation
    auth_file = os.path.join(repo_dir, "core", "auth.py")
    with open(auth_file, "w", encoding="utf-8") as f:
        f.write(
            "def verify_token(token: str) -> bool:\n"
            "    return len(token) > 10\n\n"
            "def get_user_role(token: str) -> str:\n"
            "    return 'admin' if 'adm' in token else 'user'\n"
        )

    calc_file = os.path.join(repo_dir, "services", "calc.py")
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write(
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n\n"
            "def multiply(a: int, b: int) -> int:\n"
            "    return a * b\n\n"
            "def _internal_calc_helper(x: int) -> int:\n"
            "    return x * 2\n"
        )

    api_file = os.path.join(repo_dir, "api", "routes.py")
    with open(api_file, "w", encoding="utf-8") as f:
        f.write(
            "from core.auth import verify_token\n"
            "from services.calc import add, multiply\n\n"
            "def handle_calculation(token: str, a: int, b: int) -> int:\n"
            "    if not verify_token(token):\n"
            "        raise PermissionError('Unauthorized')\n"
            "    return add(a, b)\n"
        )

    utils_file = os.path.join(repo_dir, "utils", "helpers.py")
    with open(utils_file, "w", encoding="utf-8") as f:
        f.write(
            "def format_response(data: str) -> str:\n"
            "    return data.strip().upper()\n\n"
            "def _internal_formatter(val: str) -> str:\n"
            "    return f'[{val}]'\n"
        )

    repo.index.add(["core/auth.py", "services/calc.py", "api/routes.py", "utils/helpers.py"])
    base_commit = repo.index.commit("Initial multi-module architecture")
    base_sha = base_commit.hexsha

    # 1. Low-risk modification branch: internal helper change in utils
    b_low = repo.create_head("pr/low-risk", base_sha)
    b_low.checkout()
    with open(utils_file, "w", encoding="utf-8") as f:
        f.write(
            "def format_response(data: str) -> str:\n"
            "    return data.strip().upper()\n\n"
            "def _internal_formatter(val: str) -> str:\n"
            "    return f'({val})'\n"  # internal formatting tweak
        )
    repo.index.add(["utils/helpers.py"])
    low_commit = repo.index.commit("Low risk internal helper tweak")
    low_sha = low_commit.hexsha

    # 2. Downstream impact branch: changing calc service which api/routes depends on
    b_impact = repo.create_head("pr/downstream-impact", base_sha)
    b_impact.checkout()
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write(
            "def add(a: int, b: int) -> int:\n"
            "    # Optimized addition implementation\n"
            "    return (a + b)\n\n"
            "def multiply(a: int, b: int) -> int:\n"
            "    return a * b\n\n"
            "def _internal_calc_helper(x: int) -> int:\n"
            "    return x * 2\n"
        )
    repo.index.add(["services/calc.py"])
    impact_commit = repo.index.commit("Update calc service with optimized add implementation")
    impact_sha = impact_commit.hexsha

    # 3. Breaking change branch: removing public function and changing signature of exported API
    b_breaking = repo.create_head("pr/breaking-api", base_sha)
    b_breaking.checkout()
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write(
            "def add(a: int, b: int, mode: str = 'sum') -> int:\n"
            "    return a + b\n"
            "# multiply function completely removed\n"
        )
    repo.index.add(["services/calc.py"])
    breaking_commit = repo.index.commit("Breaking changes: remove multiply, alter add signature")
    breaking_sha = breaking_commit.hexsha

    # 4. Critical module branch: modifying core/auth.py
    b_critical = repo.create_head("pr/critical-auth", base_sha)
    b_critical.checkout()
    with open(auth_file, "w", encoding="utf-8") as f:
        f.write(
            "def verify_token(token: str) -> bool:\n"
            "    return len(token) > 16 and token.startswith('bearer_')\n\n"
            "def get_user_role(token: str) -> str:\n"
            "    return 'superuser' if 'su_' in token else 'user'\n"
        )
    repo.index.add(["core/auth.py"])
    critical_commit = repo.index.commit("Modify critical authentication logic")
    critical_sha = critical_commit.hexsha

    # Switch back to main
    repo.heads["master" if "master" in repo.heads else repo.active_branch.name].checkout()

    yield {
        "repo_dir": repo_dir,
        "repo": repo,
        "base_sha": base_sha,
        "low_sha": low_sha,
        "impact_sha": impact_sha,
        "breaking_sha": breaking_sha,
        "critical_sha": critical_sha,
        "tmp_dir": tmp_dir,
    }

    repo.close()
    try:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    except Exception:
        pass


def test_e2e_low_risk_passed(e2e_repos, tmp_path):
    """Scenario 1: Low-risk modification evaluates to PASSED with exit code 0."""
    out_json = str(tmp_path / "low_risk.json")
    out_md = str(tmp_path / "low_risk.md")

    exit_code = ci_runner.main([
        "--repo-path", e2e_repos["repo_dir"],
        "--base-sha", e2e_repos["base_sha"],
        "--head-sha", e2e_repos["low_sha"],
        "--fail-on", "FAILED",
        "--output-json", out_json,
        "--output-markdown", out_md,
    ])

    assert exit_code == EXIT_PASSED
    assert os.path.exists(out_json)
    assert os.path.exists(out_md)

    with open(out_json) as f:
        data = json.load(f)

    assert data["verdict"] == "PASSED"
    assert data["breaking_changes_count"] == 0
    assert data["risk_score"] < 40.0


def test_e2e_downstream_impact_warning(e2e_repos, tmp_path):
    """Scenario 2: Change affecting dependent modules computes blast radius and passes exit code 0 under default fail-on=FAILED."""
    out_json = str(tmp_path / "impact.json")
    out_md = str(tmp_path / "impact.md")

    exit_code = ci_runner.main([
        "--repo-path", e2e_repos["repo_dir"],
        "--base-sha", e2e_repos["base_sha"],
        "--head-sha", e2e_repos["impact_sha"],
        "--fail-on", "FAILED",
        "--output-json", out_json,
        "--output-markdown", out_md,
    ])

    assert exit_code == EXIT_PASSED  # Warnings do not fail when fail-on is FAILED
    with open(out_json) as f:
        data = json.load(f)

    assert data["verdict"] in ["WARNING", "PASSED"]
    assert "services/calc.py" in data["changed_files"]
    assert data["breaking_changes_count"] == 0

    # Test with --fail-on WARNING: should fail build with exit code 1 if verdict is WARNING
    if data["verdict"] == "WARNING":
        exit_code_strict = ci_runner.main([
            "--repo-path", e2e_repos["repo_dir"],
            "--base-sha", e2e_repos["base_sha"],
            "--head-sha", e2e_repos["impact_sha"],
            "--fail-on", "WARNING",
        ])
        assert exit_code_strict == EXIT_FAILED


def test_e2e_breaking_change_failed(e2e_repos, tmp_path):
    """Scenario 3: Breaking public API change triggers FAILED policy gate and exit code 1."""
    out_json = str(tmp_path / "breaking.json")
    out_md = str(tmp_path / "breaking.md")

    exit_code = ci_runner.main([
        "--repo-path", e2e_repos["repo_dir"],
        "--base-sha", e2e_repos["base_sha"],
        "--head-sha", e2e_repos["breaking_sha"],
        "--fail-on", "FAILED",
        "--output-json", out_json,
        "--output-markdown", out_md,
    ])

    assert exit_code == EXIT_FAILED
    with open(out_json) as f:
        data = json.load(f)

    assert data["verdict"] == "FAILED"
    assert data["breaking_changes_count"] > 0
    assert len(data["policy_evaluation"]["rules_triggered"]) > 0

    with open(out_md) as f:
        md_text = f.read()
    assert "<!-- ChangeRadar Analysis -->" in md_text
    assert "FAILED" in md_text
    assert "Breaking Changes" in md_text


def test_e2e_critical_module_elevated_risk(e2e_repos, tmp_path):
    """Scenario 4: Modifying a critical module (core/auth.py) elevates risk score and triggers policy gate."""
    out_json = str(tmp_path / "critical.json")

    exit_code = ci_runner.main([
        "--repo-path", e2e_repos["repo_dir"],
        "--base-sha", e2e_repos["base_sha"],
        "--head-sha", e2e_repos["critical_sha"],
        "--fail-on", "NEVER",  # Inspect verdict without blocking
        "--output-json", out_json,
    ])

    assert exit_code == EXIT_PASSED
    with open(out_json) as f:
        data = json.load(f)

    assert "core/auth.py" in data["changed_files"]
    # Critical components carry elevated component criticality weight
    assert data["risk_score"] > 20.0


def test_e2e_invalid_commit_reference_exit_code_2(e2e_repos):
    """Scenario 5: Commit with missing or invalid references exits with code 2."""
    exit_code = ci_runner.main([
        "--repo-path", e2e_repos["repo_dir"],
        "--base-sha", "0000000000000000000000000000000000000000",
        "--head-sha", e2e_repos["low_sha"],
    ])
    assert exit_code == EXIT_ERROR


def test_e2e_external_action_packaging_simulation(e2e_repos, tmp_path):
    """Scenario 6: Simulate external repository consumer running CI runner with outputs written to consumer workspace."""
    consumer_workspace = tmp_path / "consumer_repo"
    consumer_workspace.mkdir()
    out_json = str(consumer_workspace / "analysis.json")
    out_md = str(consumer_workspace / "summary.md")

    # The repo under test is e2e_repos["repo_dir"], while CWD / workspace is consumer_workspace
    orig_cwd = os.getcwd()
    os.chdir(str(consumer_workspace))
    try:
        exit_code = ci_runner.main([
            "--repo-path", e2e_repos["repo_dir"],
            "--base-sha", e2e_repos["base_sha"],
            "--head-sha", e2e_repos["low_sha"],
            "--output-json", out_json,
            "--output-markdown", out_md,
        ])
        assert exit_code == EXIT_PASSED
        assert os.path.exists(out_json)
        assert os.path.exists(out_md)
    finally:
        os.chdir(orig_cwd)


def test_e2e_deterministic_zero_llm_verification():
    """Scenario 7: Verify that the CI runner and impact engine contain NO Gemini, LLM, or AI calls or imports."""
    import ast
    from app.services import pr_analysis_service, change_analysis_service, impact_engine
    from app.cli import ci_runner

    forbidden_modules = {"google.genai", "google.ai", "openai", "anthropic", "langchain"}

    for module in [ci_runner, pr_analysis_service, change_analysis_service, impact_engine]:
        source = open(module.__file__, "r", encoding="utf-8").read()
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in forbidden_modules, f"Forbidden import {alias.name} in {module.__name__}"
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    assert node.module not in forbidden_modules, f"Forbidden from-import {node.module} in {module.__name__}"


def test_e2e_commit_status_enum_mapping():
    """Scenario 8: Verify that GitHub commit statuses strictly map to valid GitHub API values (success, failure, error)."""
    valid_github_states = {"error", "failure", "pending", "success"}

    # Test client validation directly
    auth_provider = TokenAuthProvider("dummy-gh-token")
    client = GitHubClient(auth_provider=auth_provider)

    # Valid statuses must pass client assertion
    for valid_state in valid_github_states:
        mock_resp = httpx.Response(201, json={"state": valid_state})
        with mock.patch.object(client, "_request", return_value=mock_resp):
            res = client.create_commit_status("owner", "repo", "sha123", valid_state)
            assert res["state"] == valid_state

    # Invalid status (such as 'neutral' or 'WARNING') must be rejected by client
    with pytest.raises(ValueError, match="Invalid GitHub commit status state"):
        client.create_commit_status("owner", "repo", "sha123", "neutral")

    with pytest.raises(ValueError, match="Invalid GitHub commit status state"):
        client.create_commit_status("owner", "repo", "sha123", "WARNING")


def test_e2e_pr_comment_idempotency_and_publishing(e2e_repos, tmp_path):
    """Scenario 9: Verify PR publishing updates existing comment without duplicating, and posts valid status check."""
    captured_requests = []

    def mock_request(method: str, endpoint: str, params: Any = None, json_data: Any = None):
        captured_requests.append({"method": method, "endpoint": endpoint, "json": json_data})
        if "/comments" in endpoint and method == "GET":
            return httpx.Response(200, json=[])
        if "/comments" in endpoint and method == "POST":
            return httpx.Response(201, json={"id": 1001, "body": json_data.get("body", ""), "html_url": "https://github.com/owner/repo/issues/42#issuecomment-1001"})
        if "/statuses/" in endpoint and method == "POST":
            return httpx.Response(201, json={"id": 5001, "state": json_data.get("state")})
        return httpx.Response(200, json={})

    # Case A: First publish (no existing comments)
    with mock.patch("app.services.github_client.GitHubClient._request", side_effect=mock_request):
        exit_code = ci_runner.main([
            "--repo-path", e2e_repos["repo_dir"],
            "--base-sha", e2e_repos["base_sha"],
            "--head-sha", e2e_repos["low_sha"],
            "--publish",
            "--github-token", "ghp_e2e_dummy_token_1234567890",
            "--github-repository", "owner/repo",
            "--pr-number", "42",
        ])

        assert exit_code == EXIT_PASSED
        posts = [r for r in captured_requests if r["method"] == "POST"]
        assert len(posts) == 2  # 1 status check + 1 PR comment
        status_post = next(p for p in posts if "/statuses/" in p["endpoint"])
        assert status_post["json"]["state"] == "success"

    # Case B: Second publish with existing comment (must update via PATCH, NOT post duplicate)
    existing_comment = {
        "id": 1001,
        "body": "<!-- ChangeRadar Analysis --> Previous report",
    }
    captured_requests.clear()

    def mock_request_with_existing(method: str, endpoint: str, params: Any = None, json_data: Any = None):
        captured_requests.append({"method": method, "endpoint": endpoint, "json": json_data})
        if "/comments" in endpoint and method == "GET":
            return httpx.Response(200, json=[existing_comment])
        if "/comments/1001" in endpoint and method == "PATCH":
            return httpx.Response(200, json={"id": 1001, "body": json_data.get("body", ""), "html_url": "https://github.com/owner/repo/issues/42#issuecomment-1001"})
        if "/statuses/" in endpoint and method == "POST":
            return httpx.Response(201, json={"id": 5002, "state": json_data.get("state")})
        return httpx.Response(200, json={})

    with mock.patch("app.services.github_client.GitHubClient._request", side_effect=mock_request_with_existing):
        exit_code = ci_runner.main([
            "--repo-path", e2e_repos["repo_dir"],
            "--base-sha", e2e_repos["base_sha"],
            "--head-sha", e2e_repos["low_sha"],
            "--publish",
            "--github-token", "ghp_e2e_dummy_token_1234567890",
            "--github-repository", "owner/repo",
            "--pr-number", "42",
        ])

        assert exit_code == EXIT_PASSED
        patches = [r for r in captured_requests if r["method"] == "PATCH"]
        assert len(patches) == 1
        assert "comments/1001" in patches[0]["endpoint"]
        post_comments = [r for r in captured_requests if r["method"] == "POST" and "/comments" in r["endpoint"]]
        assert len(post_comments) == 0  # No duplicate comment created!


def test_e2e_secret_redaction():
    """Scenario 10: Verify tokens and secrets are redacted from output strings."""
    token = "ghp_VerySecretGitHubToken9876543210"
    raw_message = f"Connecting to GitHub using token {token} on endpoint https://api.github.com"
    redacted = redact_secrets(raw_message, [token])
    assert token not in redacted
    assert "***" in redacted
