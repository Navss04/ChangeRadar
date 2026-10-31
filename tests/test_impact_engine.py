"""Tests for blast-radius calculation and risk assessment in ImpactEngine."""

import pytest
from dataclasses import dataclass
from app.services.graph_service import DependencyGraph
from app.services.impact_engine import ImpactEngine


@dataclass
class DummySymbol:
    id: str
    symbol_name: str
    file_path: str
    symbol_type: str = "function"


def test_test_symbol_detection():
    engine = ImpactEngine()
    assert engine.is_test_symbol("tests/test_orders.py", "test_create_order") is True
    assert engine.is_test_symbol("src/orders.py", "test_calculation") is True
    assert engine.is_test_symbol("src/orders.py", "calculate_shipping") is False


def test_impact_engine_blast_radius():
    """Graph structure:
    calculate_shipping (callee)
      ↑ calls
    create_order (caller 1 - direct, distance 1, high risk)
      ↑ calls
    process_checkout (caller 2 - distance 2, medium risk)
      ↑ calls
    api_endpoint (caller 3 - distance 3, low risk)

    And test_shipping directly calls calculate_shipping (test, distance 1).
    """
    g = DependencyGraph()
    symbols = {
        "s1": DummySymbol("s1", "calculate_shipping", "src/shipping.py"),
        "s2": DummySymbol("s2", "create_order", "src/order.py"),
        "s3": DummySymbol("s3", "process_checkout", "src/checkout.py"),
        "s4": DummySymbol("s4", "api_endpoint", "src/api.py"),
        "s5": DummySymbol("s5", "test_shipping_calc", "tests/test_shipping.py"),
    }

    for s_id, s_obj in symbols.items():
        g.add_symbol(s_id, {"name": s_obj.symbol_name})

    # Add caller -> callee edges
    g.add_dependency("s2", "s1", "calls")  # create_order calls calculate_shipping
    g.add_dependency("s3", "s2", "calls")  # process_checkout calls create_order
    g.add_dependency("s4", "s3", "calls")  # api_endpoint calls process_checkout
    g.add_dependency("s5", "s1", "calls")  # test_shipping_calc calls calculate_shipping

    engine = ImpactEngine(max_depth=3)
    modified = [symbols["s1"]]  # calculate_shipping modified

    report = engine.analyze(
        dependency_graph=g,
        modified_symbols=modified,
        symbol_lookup=symbols,
    )

    # 1. Affected components (non-tests)
    affected_names = [f.symbol_name for f in report.affected_components]
    assert "create_order" in affected_names
    assert "process_checkout" in affected_names
    assert "api_endpoint" in affected_names

    # Check risk levels
    create_order_finding = next(f for f in report.affected_components if f.symbol_name == "create_order")
    assert create_order_finding.risk_level == "high"
    assert create_order_finding.distance == 1
    assert create_order_finding.path == ["calculate_shipping", "create_order"]

    checkout_finding = next(f for f in report.affected_components if f.symbol_name == "process_checkout")
    assert checkout_finding.risk_level == "medium"
    assert checkout_finding.distance == 2

    api_finding = next(f for f in report.affected_components if f.symbol_name == "api_endpoint")
    assert api_finding.risk_level == "low"
    assert api_finding.distance == 3

    # 2. Recommended tests
    test_names = [t.symbol_name for t in report.recommended_tests]
    assert "test_shipping_calc" in test_names
    test_finding = report.recommended_tests[0]
    assert test_finding.is_test is True

    # 3. Summary explanation
    assert "calculate_shipping" in report.summary_explanation
    assert "3 component(s)" in report.summary_explanation
    assert "1 test suite(s)" in report.summary_explanation


def test_impact_engine_no_modifications():
    g = DependencyGraph()
    engine = ImpactEngine()
    report = engine.analyze(dependency_graph=g, modified_symbols=[], symbol_lookup={})
    assert len(report.affected_components) == 0
    assert len(report.recommended_tests) == 0
    assert "No modified code symbols" in report.summary_explanation
