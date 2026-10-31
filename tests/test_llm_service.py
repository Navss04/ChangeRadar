"""Tests for LLM reasoning service and structured outputs."""

import pytest
from app.services.llm_service import MockReasoningLLMProvider, LLMImpactReport


def test_mock_llm_generate_report():
    provider = MockReasoningLLMProvider()

    modified = [
        {"name": "calculate_shipping", "file": "src/shipping.py", "type": "function"}
    ]
    affected = [
        {
            "symbol_name": "create_order",
            "file_path": "src/order.py",
            "risk_level": "high",
            "distance": 1,
            "path": ["calculate_shipping", "create_order"],
        },
        {
            "symbol_name": "estimate_delivery",
            "file_path": "src/delivery.py",
            "risk_level": "medium",
            "distance": 2,
            "path": ["calculate_shipping", "create_order", "estimate_delivery"],
        },
    ]
    semantic = [
        {"symbol_name": "shipping_calculator_helper", "similarity_score": 0.45}
    ]
    tests = [
        {"symbol_name": "test_shipping_calculation", "file_path": "tests/test_shipping.py"}
    ]

    report = provider.generate_impact_explanation(
        modified_symbols=modified,
        affected_components=affected,
        semantic_matches=semantic,
        recommended_tests=tests,
    )

    assert isinstance(report, LLMImpactReport)
    assert report.modified_symbol == "calculate_shipping"
    assert report.risk_level == "high"
    assert len(report.affected_components) == 2
    assert any("test_shipping_calculation" in v for v in report.suggested_verification)
    assert "create_order" in report.cited_symbols
    assert "estimate_delivery" in report.cited_symbols


def test_mock_llm_empty_changes():
    provider = MockReasoningLLMProvider()
    report = provider.generate_impact_explanation([], [], [], [])
    assert report.risk_level == "low"
    assert len(report.affected_components) == 0
