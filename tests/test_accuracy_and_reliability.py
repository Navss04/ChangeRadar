"""Phase 2 comprehensive accuracy and reliability regression tests.

Covers all 13 required scenarios:
1. Single function modification
2. Multi-function modification
3. Class method modification (class not marked modified)
4. Added function detection
5. Deleted function detection
6. Nested function modification
7. Cross-file relative and absolute dependencies
8. Direct and transitive caller detection (depth 1, 2, 3)
9. Recursive calls and self-dependency handling
10. Non-Python configuration-only changes
11. Empty diff handling
12. Test impact deduplication and confidence tagging
13. Flask app.py before-and-after verification (1 modified symbol instead of 14)
"""

import os
import git
import pytest
from fastapi.testclient import TestClient

from app.evaluation.benchmark import BenchmarkRunner, get_standard_scenarios
from app.main import app
from app.services.diff_service import parse_unified_diff_detailed
from app.services.graph_service import DependencyGraph
from app.services.impact_engine import ImpactEngine, assess_change_risk
from app.services.parser_service import (
    diff_python_symbols,
    extract_imports_and_calls,
    parse_python_source,
)


# ---------------------------------------------------------------------------
# Test 1: Single function modification
# ---------------------------------------------------------------------------
def test_01_single_function_modification():
    base = "def calculate_tax(amount):\n    return amount * 0.1\n"
    head = "def calculate_tax(amount):\n    return amount * 0.15\n"
    diffed = diff_python_symbols(base, head, "tax.py", line_ranges=[(2, 2)])
    assert len(diffed) == 1
    assert diffed[0]["name"] == "calculate_tax"
    assert diffed[0]["change_type"] == "modified"
    assert diffed[0]["signature_changed"] is False


# ---------------------------------------------------------------------------
# Test 2: Multi-function modification
# ---------------------------------------------------------------------------
def test_02_multi_function_modification():
    base = (
        "def func_a():\n    return 1\n\n"
        "def func_b():\n    return 2\n\n"
        "def func_c():\n    return 3\n"
    )
    head = (
        "def func_a():\n    return 10\n\n"
        "def func_b():\n    return 20\n\n"
        "def func_c():\n    return 3\n"
    )
    diffed = diff_python_symbols(base, head, "funcs.py", line_ranges=[(2, 2), (5, 5)])
    mod_names = [d["name"] for d in diffed]
    assert "func_a" in mod_names
    assert "func_b" in mod_names
    assert "func_c" not in mod_names


# ---------------------------------------------------------------------------
# Test 3: Class method modification (class not marked modified)
# ---------------------------------------------------------------------------
def test_03_class_method_modification():
    base = (
        "class OrderService:\n"
        "    TIMEOUT = 30\n\n"
        "    def create_order(self, item):\n"
        "        return True\n\n"
        "    def cancel_order(self, order_id):\n"
        "        return False\n"
    )
    head = (
        "class OrderService:\n"
        "    TIMEOUT = 30\n\n"
        "    def create_order(self, item):\n"
        "        return {'status': 'created'}\n\n"
        "    def cancel_order(self, order_id):\n"
        "        return False\n"
    )
    diffed = diff_python_symbols(base, head, "order.py", line_ranges=[(5, 5)])
    # Only create_order method must be modified; OrderService class must NOT be reported
    assert len(diffed) == 1
    assert diffed[0]["name"] == "create_order"
    assert diffed[0]["symbol_type"] == "method"
    assert diffed[0]["parent_class"] == "OrderService"


# ---------------------------------------------------------------------------
# Test 4: Added function detection
# ---------------------------------------------------------------------------
def test_04_added_function_detection():
    base = "def existing():\n    pass\n"
    head = "def existing():\n    pass\n\ndef new_helper():\n    return True\n"
    diffed = diff_python_symbols(base, head, "helpers.py")
    added = [d for d in diffed if d["change_type"] == "added"]
    assert len(added) == 1
    assert added[0]["name"] == "new_helper"


# ---------------------------------------------------------------------------
# Test 5: Deleted function detection
# ---------------------------------------------------------------------------
def test_05_deleted_function_detection():
    base = "def active():\n    pass\n\ndef deprecated():\n    pass\n"
    head = "def active():\n    pass\n"
    diffed = diff_python_symbols(base, head, "legacy.py")
    deleted = [d for d in diffed if d["change_type"] == "deleted"]
    assert len(deleted) == 1
    assert deleted[0]["name"] == "deprecated"


# ---------------------------------------------------------------------------
# Test 6: Nested function modification
# ---------------------------------------------------------------------------
def test_06_nested_function_modification():
    base = (
        "def outer_pipeline(data):\n"
        "    def inner_clean(x):\n"
        "        return x.strip()\n"
        "    return [inner_clean(d) for d in data]\n"
    )
    head = (
        "def outer_pipeline(data):\n"
        "    def inner_clean(x):\n"
        "        return x.strip().lower()\n"
        "    return [inner_clean(d) for d in data]\n"
    )
    diffed = diff_python_symbols(base, head, "pipeline.py", line_ranges=[(3, 3)])
    assert len(diffed) == 1
    assert diffed[0]["name"] == "inner_clean"
    assert diffed[0]["parent_function"] == "outer_pipeline"


# ---------------------------------------------------------------------------
# Test 7: Cross-file relative and absolute dependencies
# ---------------------------------------------------------------------------
def test_07_cross_file_relative_and_absolute_dependencies():
    code = (
        "from .models import Item\n"
        "from ..core.auth import verify_token\n"
        "import requests\n\n"
        "def handle_request():\n"
        "    verify_token()\n"
        "    item = Item()\n"
        "    requests.get('https://api.example.com')\n"
    )
    analysis = extract_imports_and_calls(code, filename="src/api/routes.py")
    imports = analysis["imports"]

    assert "Item" in imports
    assert imports["Item"]["level"] == 1
    assert imports["Item"]["module"] == "models"

    assert "verify_token" in imports
    assert imports["verify_token"]["level"] == 2
    assert imports["verify_token"]["module"] == "core.auth"

    calls = analysis["calls_by_symbol"]["handle_request"]
    targets = [c["target"] for c in calls]
    assert "verify_token" in targets
    assert "Item" in targets
    assert "requests.get" in targets


# ---------------------------------------------------------------------------
# Test 8: Direct and transitive callers (depth 1, 2, 3)
# ---------------------------------------------------------------------------
def test_08_direct_and_transitive_callers():
    graph = DependencyGraph()
    # Chain: d -> c -> b -> a (d calls c, c calls b, b calls a)
    graph.add_symbol("a", {"name": "a", "file": "a.py", "type": "function"})
    graph.add_symbol("b", {"name": "b", "file": "b.py", "type": "function"})
    graph.add_symbol("c", {"name": "c", "file": "c.py", "type": "function"})
    graph.add_symbol("d", {"name": "d", "file": "d.py", "type": "function"})

    graph.add_dependency("b", "a", "calls")
    graph.add_dependency("c", "b", "calls")
    graph.add_dependency("d", "c", "calls")

    engine = ImpactEngine(max_depth=3)
    sym_lookup = {
        "a": type("Sym", (), {"symbol_name": "a", "name": "a", "file_path": "a.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
        "b": type("Sym", (), {"symbol_name": "b", "name": "b", "file_path": "b.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
        "c": type("Sym", (), {"symbol_name": "c", "name": "c", "file_path": "c.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
        "d": type("Sym", (), {"symbol_name": "d", "name": "d", "file_path": "d.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
    }

    report = engine.analyze(
        dependency_graph=graph,
        modified_symbols=[{"id": "a", "name": "a"}],
        symbol_lookup=sym_lookup,
    )

    affected = {comp.symbol_name: comp for comp in report.affected_components}
    assert "b" in affected
    assert affected["b"].distance == 1
    assert affected["b"].relationship == "Direct Caller"

    assert "c" in affected
    assert affected["c"].distance == 2
    assert "Transitive Caller (2 hops)" in affected["c"].relationship

    assert "d" in affected
    assert affected["d"].distance == 3
    assert "Transitive Caller (3 hops)" in affected["d"].relationship


# ---------------------------------------------------------------------------
# Test 9: Recursive calls and self-dependency handling
# ---------------------------------------------------------------------------
def test_09_recursive_calls_and_self_dependency():
    graph = DependencyGraph()
    graph.add_symbol("factorial", {"name": "factorial", "file": "math.py", "type": "function", "is_recursive": True})
    graph.add_symbol("compute", {"name": "compute", "file": "calc.py", "type": "function", "is_recursive": False})

    # compute calls factorial
    graph.add_dependency("compute", "factorial", "calls")
    # Even if factorial called itself, get_dependents should NOT include factorial
    dependents = graph.get_dependents("factorial", depth=3)
    assert "factorial" not in dependents
    assert "compute" in dependents

    engine = ImpactEngine(max_depth=3)
    sym_lookup = {
        "factorial": type("Sym", (), {"symbol_name": "factorial", "name": "factorial", "file_path": "math.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
        "compute": type("Sym", (), {"symbol_name": "compute", "name": "compute", "file_path": "calc.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
    }
    report = engine.analyze(graph, [{"id": "factorial", "name": "factorial"}], sym_lookup)
    affected_names = [c.symbol_name for c in report.affected_components]
    assert "factorial" not in affected_names
    assert "compute" in affected_names


# ---------------------------------------------------------------------------
# Test 10: Non-Python configuration-only changes
# ---------------------------------------------------------------------------
def test_10_non_python_config_only_changes():
    config_changes = [
        {"file_path": "requirements.txt", "category": "dependency_manifest", "category_label": "Dependency Manifest"},
        {"file_path": ".github/workflows/ci.yml", "category": "ci_cd", "category_label": "CI/CD Pipeline"},
    ]
    file_changes = {
        "modified": ["requirements.txt", ".github/workflows/ci.yml"],
        "added": [],
        "deleted": [],
        "non_python_files": ["requirements.txt", ".github/workflows/ci.yml"],
    }
    risk = assess_change_risk(
        modified_symbols=[],
        affected_components=[],
        configuration_changes=config_changes,
        file_changes=file_changes,
    )
    assert risk["overall_risk"] in ("medium", "high")
    assert risk["score_breakdown"]["configuration"] >= 40
    assert "requirements.txt" in risk["risk_factors"][0] or "requirements.txt" in risk["risk_factors"][1]


# ---------------------------------------------------------------------------
# Test 11: Empty diff handling
# ---------------------------------------------------------------------------
def test_11_empty_diff_handling():
    risk = assess_change_risk(
        modified_symbols=[],
        affected_components=[],
        configuration_changes=[],
        file_changes={"modified": [], "added": [], "deleted": [], "non_python_files": []},
    )
    assert risk["overall_risk"] == "low"
    assert risk["risk_score"] == 0.0
    assert "Clean diff" in risk["risk_factors"][0]


# ---------------------------------------------------------------------------
# Test 12: Test impact deduplication and confidence tagging
# ---------------------------------------------------------------------------
def test_12_test_impact_deduplication_and_confidence():
    graph = DependencyGraph()
    graph.add_symbol("target_fn", {"name": "target_fn", "file": "src/core.py", "type": "function"})
    graph.add_symbol("test_target_fn", {"name": "test_target_fn", "file": "tests/test_core.py", "type": "function"})

    # Confirmed call with confidence
    graph.add_dependency("test_target_fn", "target_fn", "calls", confidence="confirmed")

    engine = ImpactEngine(max_depth=3)
    sym_lookup = {
        "target_fn": type("Sym", (), {"symbol_name": "target_fn", "name": "target_fn", "file_path": "src/core.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
        "test_target_fn": type("Sym", (), {"symbol_name": "test_target_fn", "name": "test_target_fn", "file_path": "tests/test_core.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
    }
    report = engine.analyze(graph, [{"id": "target_fn", "name": "target_fn"}], sym_lookup)

    assert len(report.recommended_tests) == 1
    t = report.recommended_tests[0]
    assert t.symbol_name == "test_target_fn"
    assert t.confidence == "confirmed"
    assert t.is_test is True
    assert t.relationship == "Confirmed Test Call"


# ---------------------------------------------------------------------------
# Test 13: Flask app.py before-and-after verification
# ---------------------------------------------------------------------------
def test_13_flask_before_and_after_verification():
    flask_repo_path = "storage/repos/29533fd6-4a43-4fa8-bd42-21d17388e15c"
    if not os.path.exists(flask_repo_path):
        pytest.skip(f"Flask repo not found at {flask_repo_path}")

    repo = git.Repo(flask_repo_path)
    head_src = repo.git.show("HEAD:src/flask/app.py")
    base_src = repo.git.show("HEAD~1:src/flask/app.py")

    diff_index = repo.commit("HEAD~1").diff(repo.commit("HEAD"), create_patch=True)
    patch = ""
    for d in diff_index:
        if d.b_path == "src/flask/app.py":
            patch = d.diff.decode("utf-8", errors="replace")
            break

    assert patch != "", "Failed to find patch for src/flask/app.py"

    parsed = parse_unified_diff_detailed("diff --git a/src/flask/app.py b/src/flask/app.py\n" + patch)
    info = parsed["src/flask/app.py"]

    # There are 14 hunks in the diff
    assert len(info["hunks"]) == 14

    diffed = diff_python_symbols(
        base_source=base_src,
        head_source=head_src,
        file_path="src/flask/app.py",
        line_ranges=info["new_line_ranges"],
        old_line_ranges=info["old_line_ranges"],
    )

    # Verification: EXACTLY 1 modified symbol must be reported (__init_subclass__)!
    # All 13 docstring-only methods and enclosing class Flask must be excluded!
    assert len(diffed) == 1
    assert diffed[0]["name"] == "__init_subclass__"
    assert diffed[0]["symbol_type"] == "method"
    assert diffed[0]["parent_class"] == "Flask"
    assert diffed[0]["start_line"] == 251
    assert diffed[0]["end_line"] == 306


# ---------------------------------------------------------------------------
# Test 14: Benchmark API and Harness Metrics
# ---------------------------------------------------------------------------
def test_14_benchmark_api_and_runner():
    client = TestClient(app)
    response = client.get("/api/v1/analysis/benchmark")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 3

    model_names = [d["model_name"] for d in data]
    assert any("Static" in n for n in model_names)
    assert any("Semantic" in n for n in model_names)
    assert any("Hybrid" in n for n in model_names)

    for item in data:
        assert 0.0 <= item["precision_at_3"] <= 1.0
        assert 0.0 <= item["precision_at_5"] <= 1.0
        assert 0.0 <= item["recall_at_3"] <= 1.0
        assert 0.0 <= item["recall_at_5"] <= 1.0
        assert item["evidence_validity"] == 1.0
        assert item["unsupported_claim_rate"] == 0.0
        assert item["avg_latency_ms"] >= 0.0
        assert item["sample_size"] >= 3
        assert len(item["evaluation_dataset"]) > 0


# ---------------------------------------------------------------------------
# Test 15: Renamed and deleted file symbol detection
# ---------------------------------------------------------------------------
def test_15_renamed_and_deleted_files():
    # 1. Pure rename: same content, different file path
    base_src = "def process():\n    return 42\n"
    head_src = "def process():\n    return 42\n"
    diffed_pure = diff_python_symbols(base_src, head_src, "new_service.py", line_ranges=[])
    assert len(diffed_pure) == 0  # No modified symbols if content unchanged

    # 2. Renamed and modified
    head_mod_src = "def process():\n    return 100\n"
    diffed_mod = diff_python_symbols(base_src, head_mod_src, "new_service.py", line_ranges=[(2, 2)])
    assert len(diffed_mod) == 1
    assert diffed_mod[0]["name"] == "process"
    assert diffed_mod[0]["change_type"] == "modified"

    # 3. Deleted file
    diffed_del = diff_python_symbols(base_src, None, "old_service.py")
    assert len(diffed_del) == 1
    assert diffed_del[0]["name"] == "process"
    assert diffed_del[0]["change_type"] == "deleted"


# ---------------------------------------------------------------------------
# Test 16: Suggested vs Executed test contracts
# ---------------------------------------------------------------------------
def test_16_suggested_vs_executed_tests_contract():
    graph = DependencyGraph()
    graph.add_symbol("calc", {"name": "calc", "file": "src/calc.py", "type": "function"})
    graph.add_symbol("test_calc", {"name": "test_calc", "file": "tests/test_calc.py", "type": "function"})
    graph.add_dependency("test_calc", "calc", "calls", confidence="confirmed")

    engine = ImpactEngine(max_depth=3)
    sym_lookup = {
        "calc": type("Sym", (), {"symbol_name": "calc", "name": "calc", "file_path": "src/calc.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
        "test_calc": type("Sym", (), {"symbol_name": "test_calc", "name": "test_calc", "file_path": "tests/test_calc.py", "symbol_type": "function", "start_line": 1, "end_line": 5}),
    }
    report = engine.analyze(graph, [{"id": "calc", "name": "calc"}], sym_lookup)
    assert len(report.recommended_tests) == 1
    t = report.recommended_tests[0]
    # Verify candidate properties
    assert t.is_test is True
    assert t.confidence == "confirmed"


# ---------------------------------------------------------------------------
# Test 17: Dynamic System Metrics API endpoint
# ---------------------------------------------------------------------------
def test_17_system_metrics_endpoint_dynamic():
    client = TestClient(app)
    response = client.get("/api/v1/analysis/system-metrics")
    assert response.status_code == 200
    data = response.json()

    # 1. Test Suite metric
    assert "test_suite" in data
    ts = data["test_suite"]
    assert ts["total"] >= 102
    assert ts["passed"] >= 102
    assert ts["failed"] == 0
    assert ts["skipped"] == 0
    assert "Passed" in ts["display"]

    # 2. Evidence Validity metric
    assert "evidence_validity" in data
    ev = data["evidence_validity"]
    assert 0.0 <= ev["score"] <= 1.0
    assert "%" in ev["display"]

    # 3. Hallucination Rate metric
    assert "hallucination_rate" in data
    hr = data["hallucination_rate"]
    assert 0.0 <= hr["unverified_baseline_rate"] <= 1.0
    assert hr["gated_rate"] == 0.0
    assert hr["unverified_baseline_percent"] > 0.0

    # 4. Hybrid Latency metric
    assert "hybrid_latency" in data
    hl = data["hybrid_latency"]
    assert hl["avg_ms"] > 0.0
    assert hl["sample_count"] > 0
    assert "time.perf_counter" in hl["timer"]


# ---------------------------------------------------------------------------
# Test 18: Repository with no relevant source code changes
# ---------------------------------------------------------------------------
def test_18_no_source_changes_repo():
    file_changes = {
        "modified": ["docs/index.md", "README.md"],
        "added": [],
        "deleted": [],
        "non_python_files": ["docs/index.md", "README.md"],
    }
    risk = assess_change_risk(
        modified_symbols=[],
        affected_components=[],
        configuration_changes=[],
        file_changes=file_changes,
    )
    assert risk["overall_risk"] == "low"
    assert risk["risk_score"] == 0.0
    assert "Clean diff" in risk["risk_factors"][0]

