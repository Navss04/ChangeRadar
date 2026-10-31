"""Tests for evidence validation and hallucination auditing."""

import pytest
from app.services.llm_service import ComponentRiskExplanation, LLMImpactReport
from app.services.validator_service import EvidenceValidator


def test_validator_with_valid_citations():
    validator = EvidenceValidator()

    report = LLMImpactReport(
        modified_symbol="calculate_shipping",
        file_path="src/shipping.py",
        risk_level="high",
        analysis_explanation="Shipping cost changed.",
        affected_components=[
            ComponentRiskExplanation(
                symbol_name="create_order",
                file_path="src/order.py",
                risk_level="high",
                explanation="Calls shipping",
            )
        ],
        suggested_verification=["Run tests"],
        cited_symbols=["calculate_shipping", "create_order"],
    )

    known_symbols = {"calculate_shipping", "create_order", "other_func"}
    res = validator.validate(report, known_symbols)

    assert res.is_valid is True
    assert res.evidence_validity_score == 1.0
    assert res.unsupported_claim_rate == 0.0
    assert len(res.unsupported_symbols) == 0
    assert len(res.sanitized_report.affected_components) == 1


def test_validator_detects_hallucinations():
    validator = EvidenceValidator(strict_threshold=0.8)

    report = LLMImpactReport(
        modified_symbol="calculate_shipping",
        file_path="src/shipping.py",
        risk_level="high",
        analysis_explanation="Shipping cost changed.",
        affected_components=[
            ComponentRiskExplanation(
                symbol_name="create_order",
                file_path="src/order.py",
                risk_level="high",
                explanation="Calls shipping",
            ),
            ComponentRiskExplanation(
                symbol_name="fake_hallucinated_endpoint",
                file_path="src/fake.py",
                risk_level="high",
                explanation="AI imagined this function",
            ),
        ],
        suggested_verification=["Run tests"],
        cited_symbols=["calculate_shipping", "create_order", "fake_hallucinated_endpoint"],
    )

    known_symbols = {"calculate_shipping", "create_order"}
    res = validator.validate(report, known_symbols)

    assert res.is_valid is False  # 2/3 = 0.667 < 0.8
    assert res.evidence_validity_score == round(2 / 3, 4)
    assert res.unsupported_claim_rate == round(1 / 3, 4)
    assert "fake_hallucinated_endpoint" in res.unsupported_symbols

    # In sanitized report, the hallucinated component is scrubbed
    sanitized_names = [c.symbol_name for c in res.sanitized_report.affected_components]
    assert "create_order" in sanitized_names
    assert "fake_hallucinated_endpoint" not in sanitized_names
