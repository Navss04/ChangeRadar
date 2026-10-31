"""Evidence validation service: audits AI impact reports to eliminate hallucinations."""

import logging
from dataclasses import dataclass
from typing import List, Set

from app.services.llm_service import LLMImpactReport

logger = logging.getLogger(__name__)


@dataclass
class ValidationResult:
    is_valid: bool
    evidence_validity_score: float  # Percentage of cited references that genuinely exist (0.0 to 1.0)
    unsupported_claim_rate: float   # Ratio of non-existent symbols cited by LLM (0.0 to 1.0)
    valid_symbols: List[str]
    unsupported_symbols: List[str]
    sanitized_report: LLMImpactReport


class EvidenceValidator:
    """Verifies that all code symbols and references cited in an AI impact report exist in the codebase."""

    def __init__(self, strict_threshold: float = 0.8):
        self.strict_threshold = strict_threshold

    def validate(
        self,
        report: LLMImpactReport,
        known_symbols: Set[str],
    ) -> ValidationResult:
        """Validate LLM citations against indexed repository AST symbols."""
        cited = list(dict.fromkeys(report.cited_symbols))
        if not cited:
            # If nothing cited, check component symbols directly
            cited = [c.symbol_name for c in report.affected_components]

        if not cited:
            return ValidationResult(
                is_valid=True,
                evidence_validity_score=1.0,
                unsupported_claim_rate=0.0,
                valid_symbols=[],
                unsupported_symbols=[],
                sanitized_report=report,
            )

        valid_symbols: List[str] = []
        unsupported_symbols: List[str] = []

        for name in cited:
            # Normalize symbol name (strip parentheses or module prefixes if present)
            clean_name = name.strip().replace("()", "").split(".")[-1]
            if clean_name in known_symbols or name in known_symbols:
                valid_symbols.append(name)
            else:
                unsupported_symbols.append(name)

        total_claims = len(cited)
        valid_count = len(valid_symbols)
        unsupported_count = len(unsupported_symbols)

        validity_score = round(valid_count / total_claims, 4) if total_claims > 0 else 1.0
        unsupported_rate = round(unsupported_count / total_claims, 4) if total_claims > 0 else 0.0

        is_valid = validity_score >= self.strict_threshold

        # Filter out hallucinated components from the sanitized report
        sanitized_components = [
            c for c in report.affected_components
            if c.symbol_name in valid_symbols or c.symbol_name.strip().replace("()", "").split(".")[-1] in known_symbols
        ]

        sanitized_report = LLMImpactReport(
            modified_symbol=report.modified_symbol,
            file_path=report.file_path,
            risk_level=report.risk_level,
            analysis_explanation=report.analysis_explanation,
            affected_components=sanitized_components,
            suggested_verification=report.suggested_verification,
            cited_symbols=valid_symbols,
        )

        return ValidationResult(
            is_valid=is_valid,
            evidence_validity_score=validity_score,
            unsupported_claim_rate=unsupported_rate,
            valid_symbols=valid_symbols,
            unsupported_symbols=unsupported_symbols,
            sanitized_report=sanitized_report,
        )
