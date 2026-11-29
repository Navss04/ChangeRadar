"""Tests for Phase 16: Repository Architecture & Code Quality Analysis."""

import ast
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import networkx as nx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.repository import Repository
from app.models.repository_file import RepositoryFile
from app.services import architecture_service, complexity_service, duplication_service, maintainability_index, smell_detector


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database session."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def test_structure_analysis():
    """Verify directory hierarchy, module grouping, entry points and config detection."""
    files = [
        RepositoryFile(repository_id="r1", file_path="app/main.py", language="python", size_bytes=500),
        RepositoryFile(repository_id="r1", file_path="app/services/user_service.py", language="python", size_bytes=1200),
        RepositoryFile(repository_id="r1", file_path="tests/test_user.py", language="python", size_bytes=800),
        RepositoryFile(repository_id="r1", file_path="package.json", language="json", size_bytes=350),
    ]
    symbols = [
        CodeSymbol(repository_id="r1", file_path="app/main.py", symbol_name="main", symbol_type="function"),
        CodeSymbol(repository_id="r1", file_path="app/services/user_service.py", symbol_name="UserService", symbol_type="class"),
    ]

    res = architecture_service.analyze_repository_structure(
        repo_root=".",
        files=files,
        symbols=symbols,
    )

    assert res["total_files"] == 4
    assert res["test_files_count"] == 1
    assert "tests/test_user.py" in res["test_files"]
    assert "package.json" in res["config_files"]
    assert any(ep["file_path"] == "app/main.py" for ep in res["entry_points"])

    mod_names = [m["module_name"] for m in res["modules"]]
    assert "app" in mod_names
    assert "app/services" in mod_names


def test_module_graph_and_circularity():
    """Verify module coupling and circular dependency detection."""
    symbols = [
        CodeSymbol(id="s1", file_path="app/services/order.py", symbol_name="create_order"),
        CodeSymbol(id="s2", file_path="app/models/order.py", symbol_name="OrderModel"),
        CodeSymbol(id="s3", file_path="app/services/payment.py", symbol_name="charge"),
    ]
    # Cycle: app/services -> app/models and app/models -> app/services
    deps = [
        Dependency(caller_id="s1", callee_id="s2", dependency_type="calls"),
        Dependency(caller_id="s2", callee_id="s3", dependency_type="calls"),
    ]

    mod_graph, coupling = architecture_service.build_module_graph(symbols, deps)
    assert mod_graph.has_edge("app/services", "app/models")
    assert mod_graph.has_edge("app/models", "app/services")

    cycles = architecture_service.detect_circular_dependencies(mod_graph)
    assert len(cycles) >= 1
    cycle_mods = cycles[0]["modules"]
    assert "app/services" in cycle_mods
    assert "app/models" in cycle_mods


def test_complexity_calculation():
    """Verify cyclomatic complexity, nesting depth, and parameter count."""
    py_code = """
def complex_fn(a, b, c, d, e, f):
    if a > 0:
        for i in range(b):
            if c:
                while d:
                    try:
                        return a + b
                    except Exception:
                        pass
    return 0
"""
    parsed = ast.parse(py_code).body[0]
    metrics = complexity_service.compute_python_function_complexity(parsed)

    assert metrics["parameter_count"] == 6
    assert metrics["cyclomatic_complexity"] >= 5
    assert metrics["max_nesting_depth"] >= 4


def test_code_duplication_detection():
    """Verify token-based code clone detection with boilerplate filtering."""
    file_a = """
def calculate_metrics_a():
    x = 100
    y = 200
    total = x + y * 1.5
    result = process_data(total)
    finalize_report(result)
    return result
"""
    file_b = """
def calculate_metrics_b():
    x = 100
    y = 200
    total = x + y * 1.5
    result = process_data(total)
    finalize_report(result)
    return result
"""
    files = {"a.py": file_a, "b.py": file_b}
    res = duplication_service.detect_code_duplication(files, min_lines=5)

    assert res["duplicate_groups_count"] >= 1
    assert res["duplication_percentage"] > 0


def test_code_smell_detection():
    """Verify smell detection rules including dead code candidate and entry-point filtering."""
    symbols = [
        CodeSymbol(id="s1", file_path="app/large.py", symbol_name="GodClass", symbol_type="class", start_line=1, end_line=350),
        CodeSymbol(id="s2", file_path="app/util.py", symbol_name="unused_internal", symbol_type="function", start_line=1, end_line=10),
        CodeSymbol(id="s3", file_path="app/main.py", symbol_name="main", symbol_type="function", start_line=1, end_line=10),
        CodeSymbol(id="s4", file_path="app/api/route.py", symbol_name="get_users", symbol_type="function", start_line=1, end_line=10),
    ]
    dependencies = []
    complexities = {
        "s1": {"lines_count": 350, "cyclomatic_complexity": 1, "max_nesting_depth": 0, "parameter_count": 0},
        "s2": {"lines_count": 10, "cyclomatic_complexity": 1, "max_nesting_depth": 0, "parameter_count": 0},
        "s3": {"lines_count": 10, "cyclomatic_complexity": 1, "max_nesting_depth": 0, "parameter_count": 0},
        "s4": {"lines_count": 10, "cyclomatic_complexity": 1, "max_nesting_depth": 0, "parameter_count": 0},
    }
    coupling = {}
    circular = []

    smells = smell_detector.detect_code_smells(
        symbols=symbols,
        dependencies=dependencies,
        symbol_complexities=complexities,
        module_coupling=coupling,
        circular_dependencies=circular,
    )

    types = [sm["smell_type"] for sm in smells]
    assert "god_class" in types
    assert "dead_code_candidate" in types

    dead_candidates = [sm["symbol_name"] for sm in smells if sm["smell_type"] == "dead_code_candidate"]
    assert "unused_internal" in dead_candidates
    # main and api routes must NOT be flagged as dead code
    assert "main" not in dead_candidates
    assert "get_users" not in dead_candidates


def test_maintainability_metrics():
    """Verify maintainability index computation and score transparency."""
    res = maintainability_index.calculate_maintainability_metrics(
        total_files=10,
        total_loc=1000,
        symbols_count=50,
        complexity_list=[{"cyclomatic_complexity": 2, "max_nesting_depth": 1}],
        module_coupling={"core": {"afferent_coupling": 2, "efferent_coupling": 1}},
        circular_dependencies=[],
        duplication_summary={"duplication_percentage": 2.0},
        smells_list=[],
        primary_language="python",
    )

    assert res["maintainability_index"] > 80.0
    assert res["maintainability_rating"] in ("A", "B")
    assert "score_breakdown" in res
    assert "penalties_breakdown" in res


def test_end_to_end_architecture_endpoints(db_session):
    """Verify architecture and code quality REST endpoints."""
    temp_dir = tempfile.mkdtemp()
    try:
        root = Path(temp_dir)
        (root / "main.py").write_text("def main(): pass", encoding="utf-8")

        repo = Repository(
            id=str(uuid.uuid4()),
            name="test-arch-repo",
            url=str(root),
            local_path=str(root),
            language="python",
            status="indexed",
        )
        db_session.add(repo)
        db_session.add(RepositoryFile(repository_id=repo.id, file_path="main.py", language="python", size_bytes=20))
        db_session.add(CodeSymbol(id="sym1", repository_id=repo.id, file_path="main.py", symbol_name="main", symbol_type="function", start_line=1, end_line=1))
        db_session.commit()

        from app.api.v1.endpoints.repositories import get_repository_architecture, get_repository_code_quality

        arch_res = get_repository_architecture(repo_id=repo.id, db=db_session)
        assert arch_res["repository_id"] == repo.id
        assert "structure" in arch_res
        assert "module_graph" in arch_res
        assert arch_res["module_graph"]["total_nodes"] >= 1

        quality_res = get_repository_code_quality(repo_id=repo.id, db=db_session)
        assert quality_res["repository_id"] == repo.id
        assert "maintainability_index" in quality_res
        assert "maintainability_rating" in quality_res
        assert "complexity_summary" in quality_res
        assert "duplication_summary" in quality_res

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
