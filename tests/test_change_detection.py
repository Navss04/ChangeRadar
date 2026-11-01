"""Unit and integration tests for Real Git Change Detection and Impact Analysis."""

import os
import shutil
import tempfile
import pytest
import git
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models.analysis_job import AnalysisJob
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.impact_finding import ImpactFinding
from app.models.repository import Repository
from app.models.user import User
from app.services import diff_service, git_service, parser_service
from app.services.change_analysis_service import ChangeAnalysisService
from app.core.exceptions import ChangeRadarException


@pytest.fixture
def temp_git_repo():
    """Create a temporary real git repository with multiple commits for testing diffs."""
    temp_dir = tempfile.mkdtemp()
    repo = git.Repo.init(temp_dir)

    # Initial commit (Commit 1)
    # File: src/calc.py
    os.makedirs(os.path.join(temp_dir, "src"), exist_ok=True)
    os.makedirs(os.path.join(temp_dir, "tests"), exist_ok=True)

    calc_file = os.path.join(temp_dir, "src", "calc.py")
    with open(calc_file, "w") as f:
        f.write(
            "def add(a, b):\n"
            "    return a + b\n\n"
            "def multiply(a, b):\n"
            "    return a * b\n\n"
            "def compute_total(x, y):\n"
            "    return add(x, y)\n"
        )

    test_file = os.path.join(temp_dir, "tests", "test_calc.py")
    with open(test_file, "w") as f:
        f.write(
            "from src.calc import add\n\n"
            "def test_add_operation():\n"
            "    assert add(1, 2) == 3\n"
        )

    readme_file = os.path.join(temp_dir, "README.md")
    with open(readme_file, "w") as f:
        f.write("# Temp Test Repo\n")

    repo.index.add(["src/calc.py", "tests/test_calc.py", "README.md"])
    commit1 = repo.index.commit("Initial commit: add calc and tests").hexsha

    # Commit 2: Modify add() in src/calc.py, add new file src/service.py, delete README.md
    with open(calc_file, "w") as f:
        f.write(
            "def add(a, b):\n"
            "    # Enhanced addition\n"
            "    total = a + b\n"
            "    return total\n\n"
            "def multiply(a, b):\n"
            "    return a * b\n\n"
            "def compute_total(x, y):\n"
            "    return add(x, y)\n"
        )

    service_file = os.path.join(temp_dir, "src", "service.py")
    with open(service_file, "w") as f:
        f.write(
            "def execute_service():\n"
            "    return 'ok'\n"
        )

    os.remove(readme_file)
    repo.index.remove(["README.md"])
    repo.index.add(["src/calc.py", "src/service.py"])
    commit2 = repo.index.commit("Commit 2: update add, add service.py, remove README").hexsha

    yield {
        "path": temp_dir,
        "repo": repo,
        "commit1": commit1,
        "commit2": commit2,
    }

    shutil.rmtree(temp_dir, ignore_errors=True)


def test_git_service_file_changes_and_diff(temp_git_repo):
    """Verify git_service accurately classifies modified, added, and deleted files."""
    path = temp_git_repo["path"]
    c1 = temp_git_repo["commit1"]
    c2 = temp_git_repo["commit2"]

    changes = git_service.get_commit_file_changes(path, c1, c2)

    assert "src/calc.py" in changes["modified"]
    assert "src/service.py" in changes["added"]
    assert "README.md" in changes["deleted"]
    assert "src/calc.py" in changes["all_python_files"]
    assert "src/service.py" in changes["all_python_files"]
    assert "README.md" in changes["non_python_files"]

    # Verify commit hash resolution
    assert git_service.validate_commit_ref(path, c1) == c1
    assert git_service.validate_commit_ref(path, "HEAD") == c2
    assert git_service.validate_commit_ref(path, "HEAD~1") == c1

    with pytest.raises(ChangeRadarException):
        git_service.validate_commit_ref(path, "non_existent_ref_999")


def test_diff_service_line_ranges(temp_git_repo):
    """Verify detailed unified diff extracts new and old line ranges."""
    path = temp_git_repo["path"]
    c1 = temp_git_repo["commit1"]
    c2 = temp_git_repo["commit2"]

    detailed = diff_service.get_git_diff_detailed(path, c1, c2)
    assert "src/calc.py" in detailed
    info = detailed["src/calc.py"]
    assert len(info["new_line_ranges"]) > 0
    # Modified lines are in add(): lines 1 to 4
    start, end = info["new_line_ranges"][0]
    assert start >= 1 and end <= 5


def test_symbol_matching_and_dependency_traversal():
    """Verify end-to-end ChangeAnalysisService on a controlled DB fixture."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    try:
        user = User(email="analyst@changeradar.io", name="Analyst")
        db.add(user)
        db.commit()

        repo = Repository(
            user_id=user.id,
            name="demo-math",
            url="https://github.com/example/demo-math",
            local_path=".",
            branch="main",
            status="indexed",
        )
        db.add(repo)
        db.commit()

        # Add symbols: add(), compute_total(), process_checkout(), test_add()
        s_add = CodeSymbol(
            repository_id=repo.id,
            file_path="src/calc.py",
            symbol_name="add",
            symbol_type="function",
            start_line=1,
            end_line=5,
        )
        s_compute = CodeSymbol(
            repository_id=repo.id,
            file_path="src/calc.py",
            symbol_name="compute_total",
            symbol_type="function",
            start_line=10,
            end_line=15,
        )
        s_checkout = CodeSymbol(
            repository_id=repo.id,
            file_path="src/checkout.py",
            symbol_name="process_checkout",
            symbol_type="function",
            start_line=20,
            end_line=30,
        )
        s_test = CodeSymbol(
            repository_id=repo.id,
            file_path="tests/test_calc.py",
            symbol_name="test_add_operation",
            symbol_type="function",
            start_line=1,
            end_line=10,
        )
        db.add_all([s_add, s_compute, s_checkout, s_test])
        db.commit()

        # Dependencies:
        # compute_total -> add (Hop 1, Direct caller)
        # process_checkout -> compute_total (Hop 2, Transitive)
        # test_add_operation -> add (Hop 1, Test caller)
        db.add(Dependency(repository_id=repo.id, caller_id=s_compute.id, callee_id=s_add.id, dependency_type="calls"))
        db.add(Dependency(repository_id=repo.id, caller_id=s_checkout.id, callee_id=s_compute.id, dependency_type="calls"))
        db.add(Dependency(repository_id=repo.id, caller_id=s_test.id, callee_id=s_add.id, dependency_type="calls"))
        db.commit()

        service = ChangeAnalysisService(max_depth=3)
        changes = {
            "file_changes": {
                "modified": ["src/calc.py"],
                "added": [],
                "deleted": [],
                "renamed": [],
                "all_python_files": ["src/calc.py"],
                "non_python_files": [],
            },
            "detailed_diff": {
                "src/calc.py": {
                    "new_line_ranges": [(2, 4)],
                    "old_line_ranges": [(1, 2)],
                }
            },
        }

        # Step: Detect symbols
        mod_symbols = service.detect_symbol_changes(
            repo.id, repo.local_path, "c1", "c2", changes, db
        )
        assert len(mod_symbols) == 1
        assert mod_symbols[0]["name"] == "add"
        assert mod_symbols[0]["change_type"] == "modified"

        # Step: Analyze impact
        report = service.analyze_impact(
            repo=repo,
            base_commit="c1",
            head_commit="c2",
            base_sha="1111111111111111111111111111111111111111",
            head_sha="2222222222222222222222222222222222222222",
            changes=changes,
            modified_symbols=mod_symbols,
            db=db,
        )

        assert report["overall_risk"] == "high"
        assert len(report["affected_components"]) == 2

        # compute_total is direct caller (Hop 1)
        compute_comp = next(c for c in report["affected_components"] if c["symbol_name"] == "compute_total")
        assert compute_comp["distance"] == 1
        assert compute_comp["relationship"] == "Direct Caller"
        assert compute_comp["risk_level"] == "high"

        # process_checkout is transitive caller (Hop 2)
        checkout_comp = next(c for c in report["affected_components"] if c["symbol_name"] == "process_checkout")
        assert checkout_comp["distance"] == 2
        assert "Transitive Caller" in checkout_comp["relationship"]
        assert checkout_comp["risk_level"] == "medium"
        assert checkout_comp["call_chain"] == ["add", "compute_total", "process_checkout"]

        # Tests
        test_names = [t["test_name"] for t in report["recommended_tests"]]
        assert "test_add_operation" in test_names
        test_finding = report["recommended_tests"][0]
        assert test_finding["distance"] == 1

        # Suggested verifications
        assert any("test_add_operation" in v for v in report["suggested_verification"])

    finally:
        db.close()


def test_empty_diff_handling():
    """Verify empty diffs produce clean report without crashing."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    try:
        user = User(email="empty@changeradar.io", name="Empty Tester")
        db.add(user)
        db.commit()

        repo = Repository(
            user_id=user.id,
            name="empty-repo",
            url="https://github.com/example/empty",
            local_path=".",
            status="indexed",
        )
        db.add(repo)
        db.commit()

        service = ChangeAnalysisService()
        empty_changes = {
            "file_changes": {
                "modified": [],
                "added": [],
                "deleted": [],
                "renamed": [],
                "all_python_files": [],
                "non_python_files": [],
            },
            "detailed_diff": {},
        }

        report = service.analyze_impact(
            repo=repo,
            base_commit="HEAD",
            head_commit="HEAD",
            base_sha="abc1234",
            head_sha="abc1234",
            changes=empty_changes,
            modified_symbols=[],
            db=db,
        )

        assert report["overall_risk"] == "low"
        assert len(report["modified_symbols"]) == 0
        assert len(report["affected_components"]) == 0
        assert "No Python code symbol modifications" in report["summary_explanation"]
    finally:
        db.close()


def test_analysis_api_endpoints_integration(temp_git_repo):
    """Verify analysis endpoints: create_analysis_job, run_direct_analysis, and get_job_impact_report."""
    path = temp_git_repo["path"]
    c1 = temp_git_repo["commit1"]
    c2 = temp_git_repo["commit2"]

    # In-memory test db
    test_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(test_engine)
    TestingSessionLocal = sessionmaker(bind=test_engine)
    db = TestingSessionLocal()

    from fastapi import BackgroundTasks, HTTPException
    from app.api.v1.endpoints.analysis import (
        create_analysis_job,
        get_analysis_job,
        get_job_impact_report,
        run_direct_analysis,
    )
    from app.schemas.analysis import AnalysisJobCreate

    try:
        user = User(email="api@changeradar.io", name="API User")
        db.add(user)
        db.commit()

        repo = Repository(
            id="11111111-2222-3333-4444-555555555555",
            user_id=user.id,
            name="temp-api-repo",
            url="https://github.com/example/temp-api",
            local_path=path,
            branch="main",
            status="indexed",
        )
        db.add(repo)
        db.commit()

        # Add CodeSymbol for add() in src/calc.py
        sym_add = CodeSymbol(
            repository_id=repo.id,
            file_path="src/calc.py",
            symbol_name="add",
            symbol_type="function",
            start_line=1,
            end_line=5,
        )
        sym_compute = CodeSymbol(
            repository_id=repo.id,
            file_path="src/calc.py",
            symbol_name="compute_total",
            symbol_type="function",
            start_line=10,
            end_line=15,
        )
        sym_test = CodeSymbol(
            repository_id=repo.id,
            file_path="tests/test_calc.py",
            symbol_name="test_add_operation",
            symbol_type="function",
            start_line=1,
            end_line=10,
        )
        db.add_all([sym_add, sym_compute, sym_test])
        db.commit()

        # Dependency: compute_total -> add, test_add_operation -> add
        db.add(Dependency(repository_id=repo.id, caller_id=sym_compute.id, callee_id=sym_add.id, dependency_type="calls"))
        db.add(Dependency(repository_id=repo.id, caller_id=sym_test.id, callee_id=sym_add.id, dependency_type="calls"))
        db.commit()

        # Test 1: Invalid repository raises 404
        with pytest.raises(HTTPException) as exc_info:
            create_analysis_job(
                AnalysisJobCreate(
                    repo_id="00000000-0000-0000-0000-000000000000",
                    base_commit=c1,
                    head_commit=c2,
                ),
                background_tasks=BackgroundTasks(),
                db=db,
            )
        assert exc_info.value.status_code == 404

        # Test 2: Invalid commit ref raises 400
        with pytest.raises(HTTPException) as exc_info:
            create_analysis_job(
                AnalysisJobCreate(
                    repo_id=repo.id,
                    base_commit="invalid_ref_branch_xyz",
                    head_commit=c2,
                ),
                background_tasks=BackgroundTasks(),
                db=db,
            )
        assert exc_info.value.status_code == 400

        # Test 3: Synchronous create_analysis_job
        job = create_analysis_job(
            AnalysisJobCreate(
                repo_id=repo.id,
                base_commit=c1,
                head_commit=c2,
            ),
            background_tasks=BackgroundTasks(),
            sync=True,
            db=db,
        )
        assert job.status == "completed"

        # Test 4: get_job_impact_report
        report = get_job_impact_report(job.id, db=db)
        assert report["status"] == "completed"
        assert report["overall_risk"] == "high"
        assert len(report["modified_symbols"]) >= 1
        assert any(m["name"] == "add" for m in report["modified_symbols"])
        assert any(c["symbol_name"] == "compute_total" for c in report["affected_components"])
        assert len(report["suggested_verification"]) > 0

        # Test 5: run_direct_analysis
        direct_report = run_direct_analysis(
            AnalysisJobCreate(
                repo_id=repo.id,
                base_commit=c1,
                head_commit=c2,
            ),
            db=db,
        )
        assert direct_report["overall_risk"] == "high"
        assert len(direct_report["affected_components"]) >= 1
        assert direct_report["repository_name"] == "temp-api-repo"

    finally:
        db.close()


def test_real_repo_change_analysis_click_or_flask():
    """Verify change analysis works on actual indexed repositories in storage/repos."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        # Find click or flask in DB
        repo = (
            db.query(Repository)
            .filter(Repository.status == "indexed", Repository.name.in_(["click", "flask"]))
            .first()
        )
        if not repo or not repo.local_path or not os.path.exists(repo.local_path):
            pytest.skip("No indexed click or flask repository found in local database.")

        service = ChangeAnalysisService()
        job = AnalysisJob(
            repository_id=repo.id,
            base_commit="HEAD~1",
            head_commit="HEAD",
            status="pending",
        )
        db.add(job)
        db.commit()

        report = service.run_analysis_for_job(job.id, db=db)

        assert report["status"] == "completed"
        assert report["repository_name"] == repo.name
        assert "diff_summary" in report
        assert "modified_symbols" in report
        assert "affected_components" in report
        assert "recommended_tests" in report
        assert "suggested_verification" in report
        assert len(report["suggested_verification"]) > 0

    finally:
        db.close()

