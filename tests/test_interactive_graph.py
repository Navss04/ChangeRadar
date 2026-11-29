"""Unit and integration tests for Phase 14: Interactive Dependency Graph & Impact Visualization."""

import uuid
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi import HTTPException

from app.database import Base
from app.models.analysis_job import AnalysisJob
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.repository import Repository
from app.services.change_analysis_service import (
    ChangeAnalysisService,
    _detect_symbol_language,
    _get_code_preview,
)
from app.services.graph_service import DependencyGraph
from app.api.v1.endpoints.analysis import get_job_dependency_graph
from app.api.v1.endpoints.repositories import get_repository_graph


@pytest.fixture
def test_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def test_detect_symbol_language():
    """Verify multi-language file extension classification."""
    assert _detect_symbol_language("src/main.py") == "python"
    assert _detect_symbol_language("src/index.ts") == "typescript"
    assert _detect_symbol_language("src/types.d.ts") == "typescript"
    assert _detect_symbol_language("components/app.tsx") == "tsx"
    assert _detect_symbol_language("lib/util.js") == "javascript"
    assert _detect_symbol_language("router.go") == "go"
    assert _detect_symbol_language("Service.java") == "java"
    assert _detect_symbol_language("lib.rs") == "rust"
    assert _detect_symbol_language("zip.c") == "c"
    assert _detect_symbol_language("format.h") == "c"
    assert _detect_symbol_language("fmt.cpp") == "cpp"
    assert _detect_symbol_language("package.json") == "json"
    assert _detect_symbol_language("Cargo.toml") == "toml"
    assert _detect_symbol_language("unknown.xyz") == "other"
    assert _detect_symbol_language("") == "unknown"


def test_get_code_preview_safety(tmp_path):
    """Verify safe line range extraction and traversal protection."""
    test_file = tmp_path / "sample.py"
    test_file.write_text("\n".join([f"line_{i}" for i in range(1, 51)]), encoding="utf-8")

    # Valid snippet
    snippet = _get_code_preview(str(tmp_path), "sample.py", start_line=5, end_line=10)
    assert snippet is not None
    assert "line_5" in snippet
    assert "line_10" in snippet

    # Path traversal protection
    assert _get_code_preview(str(tmp_path), "../outside.py", 1, 5) is None

    # Missing file protection
    assert _get_code_preview(str(tmp_path), "non_existent.py", 1, 5) is None

    # Invalid line ranges
    assert _get_code_preview(str(tmp_path), "sample.py", 0, 5) is None
    assert _get_code_preview(str(tmp_path), "sample.py", 100, 110) is None


def test_build_interactive_graph_structures(test_db):
    """Verify rich flow graph construction, before-and-after change statuses, and metrics."""
    repo = Repository(
        id=str(uuid.uuid4()),
        name="test-repo",
        url="https://github.com/example/test-repo.git",
        branch="main",
    )
    test_db.add(repo)
    test_db.commit()

    service = ChangeAnalysisService()
    dep_graph = DependencyGraph()

    # Add symbols to NetworkX graph
    # sym_a is modified, sym_b calls sym_a (direct), sym_c calls sym_b (indirect), test_a tests sym_a
    dep_graph.add_symbol("sym_a", {"name": "calculate_tax", "file": "src/tax.py"})
    dep_graph.add_symbol("sym_b", {"name": "checkout_cart", "file": "src/cart.py"})
    dep_graph.add_symbol("sym_c", {"name": "api_checkout_handler", "file": "src/api.py"})
    dep_graph.add_symbol("test_a", {"name": "test_calculate_tax", "file": "tests/test_tax.py"})
    dep_graph.add_symbol("sym_ctx", {"name": "format_currency", "file": "src/format.py"})

    # Edges: caller -> callee
    dep_graph.add_dependency("sym_b", "sym_a", "calls")
    dep_graph.add_dependency("sym_c", "sym_b", "calls")
    dep_graph.add_dependency("test_a", "sym_a", "calls")
    dep_graph.add_dependency("sym_a", "sym_ctx", "calls")

    sym_lookup = {
        "sym_a": type("Sym", (), {"id": "sym_a", "symbol_name": "calculate_tax", "file_path": "src/tax.py", "symbol_type": "function", "start_line": 10, "end_line": 25})(),
        "sym_b": type("Sym", (), {"id": "sym_b", "symbol_name": "checkout_cart", "file_path": "src/cart.py", "symbol_type": "function", "start_line": 50, "end_line": 70})(),
        "sym_c": type("Sym", (), {"id": "sym_c", "symbol_name": "api_checkout_handler", "file_path": "src/api.py", "symbol_type": "function", "start_line": 100, "end_line": 120})(),
        "test_a": type("Sym", (), {"id": "test_a", "symbol_name": "test_calculate_tax", "file_path": "tests/test_tax.py", "symbol_type": "test", "start_line": 5, "end_line": 18})(),
        "sym_ctx": type("Sym", (), {"id": "sym_ctx", "symbol_name": "format_currency", "file_path": "src/format.py", "symbol_type": "function", "start_line": 1, "end_line": 8})(),
    }

    modified_symbols = [
        {
            "id": "sym_a",
            "name": "calculate_tax",
            "file_path": "src/tax.py",
            "symbol_type": "function",
            "change_type": "modified",
            "start_line": 10,
            "end_line": 25,
        }
    ]

    affected_components = [
        {
            "symbol_id": "sym_b",
            "symbol_name": "checkout_cart",
            "file_path": "src/cart.py",
            "symbol_type": "function",
            "distance": 1,
            "risk_level": "high",
            "relationship": "Direct Caller",
            "call_chain": ["calculate_tax", "checkout_cart"],
            "start_line": 50,
            "end_line": 70,
        },
        {
            "symbol_id": "sym_c",
            "symbol_name": "api_checkout_handler",
            "file_path": "src/api.py",
            "symbol_type": "function",
            "distance": 2,
            "risk_level": "medium",
            "relationship": "Transitive Caller (2 hops)",
            "call_chain": ["calculate_tax", "checkout_cart", "api_checkout_handler"],
            "start_line": 100,
            "end_line": 120,
        },
    ]

    recommended_tests = [
        {
            "symbol_id": "test_a",
            "test_name": "test_calculate_tax",
            "file_path": "tests/test_tax.py",
            "distance": 1,
            "risk_level": "low",
            "confidence": "confirmed",
            "relationship": "Confirmed Test Call",
            "associated_source_symbol": "calculate_tax",
            "call_chain": ["test_calculate_tax"],
            "start_line": 5,
            "end_line": 18,
        }
    ]

    result = service.build_interactive_graph(
        repo=repo,
        modified_symbols=modified_symbols,
        affected_components=affected_components,
        recommended_tests=recommended_tests,
        dependency_graph=dep_graph,
        sym_lookup=sym_lookup,
        overall_risk="high",
        risk_score=0.65,
    )

    nodes = result["nodes"]
    edges = result["edges"]
    summary = result["summary"]
    filters_meta = result["filters_meta"]

    # Verify node roles
    role_map = {n["id"]: n["role"] for n in nodes}
    assert role_map["sym_a"] == "modified"
    assert role_map["sym_b"] == "directly_affected"
    assert role_map["sym_c"] == "indirectly_affected"
    assert role_map["test_a"] == "test"

    # Verify summary metrics
    assert summary["modified_symbols_count"] == 1
    assert summary["directly_affected_count"] == 1
    assert summary["indirectly_affected_count"] == 1
    assert summary["related_tests_count"] == 1
    assert summary["max_dependency_depth"] == 2
    assert summary["overall_risk"] == "high"

    # Verify edge presence and caller-callee mapping
    edge_pairs = {(e["source"], e["target"]) for e in edges}
    assert ("sym_b", "sym_a") in edge_pairs
    assert ("sym_c", "sym_b") in edge_pairs

    # Verify filters metadata
    assert "python" in filters_meta["languages"]
    assert "modified" in filters_meta["impact_statuses"]
    assert "directly_affected" in filters_meta["impact_statuses"]


def test_job_dependency_graph_endpoint_and_isolation(test_db):
    """Verify GET /api/v1/analysis/{job_id}/graph endpoint and repository isolation."""
    repo_a = Repository(id=str(uuid.uuid4()), name="repo-alpha", url="https://github.com/a/alpha.git", branch="main")
    repo_b = Repository(id=str(uuid.uuid4()), name="repo-beta", url="https://github.com/b/beta.git", branch="main")
    test_db.add_all([repo_a, repo_b])
    test_db.commit()

    # Create AnalysisJob in Repo A
    job_a = AnalysisJob(
        id=str(uuid.uuid4()),
        repository_id=repo_a.id,
        base_commit="HEAD~1",
        head_commit="HEAD",
        status="completed",
    )
    test_db.add(job_a)

    # Add symbols and dependencies in Repo A
    sym_a1 = CodeSymbol(id=str(uuid.uuid4()), repository_id=repo_a.id, symbol_name="func_a1", file_path="src/a.py", symbol_type="function", start_line=1, end_line=10)
    sym_a2 = CodeSymbol(id=str(uuid.uuid4()), repository_id=repo_a.id, symbol_name="func_a2", file_path="src/a.py", symbol_type="function", start_line=15, end_line=25)
    test_db.add_all([sym_a1, sym_a2])
    test_db.commit()

    dep_a = Dependency(id=str(uuid.uuid4()), repository_id=repo_a.id, caller_id=sym_a2.id, callee_id=sym_a1.id, dependency_type="calls")
    test_db.add(dep_a)

    # Add symbols in Repo B to test isolation
    sym_b1 = CodeSymbol(id=str(uuid.uuid4()), repository_id=repo_b.id, symbol_name="secret_b1", file_path="src/b.py", symbol_type="function", start_line=1, end_line=10)
    test_db.add(sym_b1)
    test_db.commit()

    # Query graph endpoint for Job A
    resp = get_job_dependency_graph(job_id=job_a.id, db=test_db)
    assert resp["job_id"] == job_a.id
    assert resp["repository_id"] == repo_a.id

    # Verify Repo B symbols are strictly isolated (zero leakage)
    all_returned_node_names = [n["name"] for n in resp["nodes"]]
    assert "secret_b1" not in all_returned_node_names


def test_job_dependency_graph_nonexistent_job_404(test_db):
    """Ensure querying missing job raises 404."""
    with pytest.raises(HTTPException) as exc_info:
        get_job_dependency_graph("missing-job-xyz", db=test_db)
    assert exc_info.value.status_code == 404


def test_repository_graph_endpoint(test_db):
    """Verify GET /api/v1/repositories/{repo_id}/graph endpoint."""
    repo = Repository(id=str(uuid.uuid4()), name="explore-repo", url="https://github.com/e/explore.git", branch="main")
    test_db.add(repo)
    test_db.commit()

    s1 = CodeSymbol(id=str(uuid.uuid4()), repository_id=repo.id, symbol_name="handle_req", file_path="app.py", symbol_type="function", start_line=1, end_line=10)
    s2 = CodeSymbol(id=str(uuid.uuid4()), repository_id=repo.id, symbol_name="auth", file_path="auth.py", symbol_type="function", start_line=1, end_line=10)
    test_db.add_all([s1, s2])
    test_db.commit()

    d1 = Dependency(id=str(uuid.uuid4()), repository_id=repo.id, caller_id=s1.id, callee_id=s2.id, dependency_type="calls")
    test_db.add(d1)
    test_db.commit()

    res = get_repository_graph(repo_id=repo.id, db=test_db)
    assert res["repository_id"] == repo.id
    assert res["total_nodes"] == 2
    assert res["total_edges"] == 1
    assert res["edges"][0]["source"] == s1.id
    assert res["edges"][0]["target"] == s2.id
