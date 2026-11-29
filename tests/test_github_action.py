"""Tests for ChangeRadar GitHub Action configuration and execution contract (Phase 19.6).

Verifies:
1. action.yml schema, inputs, outputs, and composite runs definition.
2. Sample workflow (.github/workflows/changeradar.yml) structure and permissions.
3. --base-ref and --head-ref CLI aliases.
4. --risk-threshold enforcement (blocking when breached, passing when below).
5. $GITHUB_STEP_SUMMARY generation and idempotent appending.
6. GitHub Actions annotation logging (::notice::, ::warning::, ::error::).
7. Process exit codes contract (0: pass/warn, 1: failed/blocked, 2: error, 3: invalid args).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from typing import Any, Dict

import git
import pytest
import yaml

from app.cli import ci_runner
from app.cli.ci_runner import (
    EXIT_ERROR,
    EXIT_FAILED,
    EXIT_INVALID_ARGS,
    EXIT_PASSED,
    run_ci_analysis,
)


@pytest.fixture
def temp_git_repo():
    """Create a temporary local Git repository with base and head commits."""
    tmp_dir = tempfile.mkdtemp(prefix="changeradar_test_gha_")
    repo_dir = os.path.join(tmp_dir, "repo")
    os.makedirs(repo_dir, exist_ok=True)

    repo = git.Repo.init(repo_dir)
    repo.config_writer().set_value("user", "name", "ChangeRadar Action Test").release()
    repo.config_writer().set_value("user", "email", "gha@changeradar.local").release()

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

    # Branch 1: Safe change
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

    # Branch 2: Breaking change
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
# 1. action.yml Schema & Structure Validation
# ---------------------------------------------------------------------------


def test_action_yml_schema_and_structure():
    """Verify action.yml contains valid YAML and all required inputs, outputs, and runs configuration."""
    action_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), "action.yml")
    assert os.path.isfile(action_file), f"action.yml missing at {action_file}"

    with open(action_file, "r", encoding="utf-8") as f:
        action_data = yaml.safe_load(f)

    # Metadata
    assert "ChangeRadar" in action_data.get("name", "")
    assert action_data.get("author") == "ChangeRadar Team"
    assert "activity" in action_data.get("branding", {}).get("icon", "")

    # Expected inputs
    inputs = action_data.get("inputs", {})
    expected_inputs = [
        "base-sha",
        "base-ref",
        "head-sha",
        "head-ref",
        "repo-path",
        "risk-threshold",
        "fail-on",
        "publish",
        "github-token",
        "pr-number",
        "output-json",
        "output-markdown",
        "install-deps",
    ]
    for inp in expected_inputs:
        assert inp in inputs, f"action.yml missing required input '{inp}'"

    # Expected outputs
    outputs = action_data.get("outputs", {})
    expected_outputs = [
        "verdict",
        "risk-score",
        "changed-files",
        "blast-radius",
        "breaking-changes",
        "report-path",
        "summary-path",
    ]
    for outp in expected_outputs:
        assert outp in outputs, f"action.yml missing required output '{outp}'"

    # Runs specification
    runs = action_data.get("runs", {})
    assert runs.get("using") == "composite"
    steps = runs.get("steps", [])
    assert len(steps) >= 1
    runner_step = steps[0]
    assert runner_step.get("shell") == "bash"
    assert "python -m app.cli.ci_runner" in runner_step.get("run", "")


# ---------------------------------------------------------------------------
# 2. Sample Workflow Validation
# ---------------------------------------------------------------------------


def test_sample_workflow_schema():
    """Verify sample .github/workflows/changeradar.yml is valid and specifies proper permissions and fetch-depth."""
    workflow_file = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        ".github",
        "workflows",
        "changeradar.yml",
    )
    assert os.path.isfile(workflow_file), f"Workflow missing at {workflow_file}"

    with open(workflow_file, "r", encoding="utf-8") as f:
        wf = yaml.safe_load(f)

    # Triggers ('on' may be parsed as 'on' or boolean True in YAML 1.1)
    on_triggers = wf.get("on") or wf.get(True) or {}
    assert "pull_request" in on_triggers

    # Permissions block
    perms = wf.get("permissions", {})
    assert perms.get("contents") == "read"
    assert perms.get("pull-requests") == "write"
    assert perms.get("statuses") == "write"

    # Job & Checkout depth
    jobs = wf.get("jobs", {})
    assert "impact-analysis" in jobs
    steps = jobs["impact-analysis"].get("steps", [])
    checkout_step = next((s for s in steps if "checkout" in s.get("uses", "")), None)
    assert checkout_step is not None
    assert checkout_step.get("with", {}).get("fetch-depth") == 0


# ---------------------------------------------------------------------------
# 3. Base-Ref and Head-Ref CLI Aliases
# ---------------------------------------------------------------------------


def test_base_ref_and_head_ref_aliases(temp_git_repo):
    """Verify runner correctly accepts --base-ref and --head-ref aliases."""
    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_ref=temp_git_repo["base_sha"],
        head_ref=temp_git_repo["safe_sha"],
        quiet=True,
    )
    assert code == EXIT_PASSED
    assert report["base_sha"] == temp_git_repo["base_sha"]
    assert report["head_sha"] == temp_git_repo["safe_sha"]
    assert report["verdict"] == "PASSED"

    # Also test CLI argument parsing with --base-ref and --head-ref
    parser = ci_runner.build_parser()
    args = parser.parse_args([
        "--base-ref", "origin/main",
        "--head-ref", "feat/my-branch",
        "--risk-threshold", "65.5",
    ])
    assert args.base_sha == "origin/main"
    assert args.head_sha == "feat/my-branch"
    assert args.risk_threshold == 65.5


# ---------------------------------------------------------------------------
# 4. Risk Threshold Enforcement
# ---------------------------------------------------------------------------


def test_risk_threshold_blocked_when_exceeded(temp_git_repo):
    """Verify that setting a low risk-threshold fails the gate even on non-breaking changes."""
    # First, run without threshold to get baseline risk score
    code_base, report_base = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        quiet=True,
    )
    assert code_base == EXIT_PASSED
    baseline_score = report_base["risk_score"]

    # Now set a threshold strictly below the baseline score
    strict_threshold = max(0.0, baseline_score - 1.0)
    code_strict, report_strict = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        risk_threshold=strict_threshold,
        quiet=True,
    )
    assert code_strict == EXIT_FAILED
    assert report_strict["verdict"] == "FAILED"
    assert report_strict["risk_threshold"] == strict_threshold
    assert "Configured Risk Threshold Exceeded" in [
        r.get("name") for r in report_strict["policy_evaluation"]["rules_triggered"]
    ]


def test_risk_threshold_passed_when_below(temp_git_repo):
    """Verify that setting a generous risk-threshold allows the gate to pass."""
    code, report = run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        risk_threshold=95.0,
        quiet=True,
    )
    assert code == EXIT_PASSED
    assert report["verdict"] == "PASSED"
    assert report["risk_threshold"] == 95.0


# ---------------------------------------------------------------------------
# 5. GITHUB_STEP_SUMMARY Generation
# ---------------------------------------------------------------------------


def test_github_step_summary_generation(temp_git_repo, monkeypatch):
    """Verify runner appends markdown summary to $GITHUB_STEP_SUMMARY when variable is set."""
    tmp_dir = tempfile.mkdtemp()
    step_summary_file = os.path.join(tmp_dir, "step_summary.md")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", step_summary_file)

    try:
        code, report = run_ci_analysis(
            repo_path=temp_git_repo["repo_dir"],
            base_sha=temp_git_repo["base_sha"],
            head_sha=temp_git_repo["safe_sha"],
            quiet=True,
        )
        assert code == EXIT_PASSED
        assert os.path.isfile(step_summary_file)

        with open(step_summary_file, "r", encoding="utf-8") as f:
            content = f.read()

        assert "<!-- ChangeRadar Analysis -->" in content
        assert "ChangeRadar Analysis Summary" in content
        assert "Policy Gate Verdict" in content

        # Verify idempotent second run (does not duplicate block)
        run_ci_analysis(
            repo_path=temp_git_repo["repo_dir"],
            base_sha=temp_git_repo["base_sha"],
            head_sha=temp_git_repo["safe_sha"],
            quiet=True,
        )
        with open(step_summary_file, "r", encoding="utf-8") as f:
            content2 = f.read()
        assert content2.count("<!-- ChangeRadar Analysis -->") == 1

    finally:
        shutil.rmtree(tmp_dir)


# ---------------------------------------------------------------------------
# 6. GitHub Actions Log Annotations
# ---------------------------------------------------------------------------


def test_github_actions_annotations(temp_git_repo, monkeypatch, capsys):
    """Verify GitHub Actions annotation commands (::notice::, ::error::) are emitted in CI environment."""
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    # Safe change -> ::notice::
    run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["safe_sha"],
        quiet=False,
    )
    captured = capsys.readouterr().out
    assert "::notice title=ChangeRadar Policy Gate::" in captured

    # Breaking change -> ::error::
    run_ci_analysis(
        repo_path=temp_git_repo["repo_dir"],
        base_sha=temp_git_repo["base_sha"],
        head_sha=temp_git_repo["breaking_sha"],
        quiet=False,
    )
    captured_err = capsys.readouterr().out
    assert "::error title=ChangeRadar Policy Gate::" in captured_err


# ---------------------------------------------------------------------------
# 7. Process Exit Codes Contract
# ---------------------------------------------------------------------------


def test_exit_codes_contract():
    """Verify stability of process exit code constants."""
    assert EXIT_PASSED == 0
    assert EXIT_FAILED == 1
    assert EXIT_ERROR == 2
    assert EXIT_INVALID_ARGS == 3
