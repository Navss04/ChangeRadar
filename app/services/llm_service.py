"""Deterministic Reasoning Service: generates structured, evidence-backed impact assessments."""

import json
import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class ComponentRiskExplanation(BaseModel):
    symbol_name: str
    file_path: str = ""
    line_range: str = ""
    relationship_source: str = "CONFIRMED_STATIC"
    risk_level: str  # "high", "medium", "low"
    explanation: str
    evidence_path: List[str] = Field(default_factory=list)


class LLMImpactReport(BaseModel):
    modified_symbol: str
    file_path: str
    risk_level: str  # "high", "medium", "low"
    analysis_explanation: str
    affected_components: List[ComponentRiskExplanation] = Field(default_factory=list)
    suggested_verification: List[str] = Field(default_factory=list)
    cited_symbols: List[str] = Field(default_factory=list)
    uncertainty_notes: List[str] = Field(default_factory=list)
    evidence_warnings: List[str] = Field(default_factory=list)
    provider_used: str = "deterministic"


def validate_rag_evidence(
    report: LLMImpactReport,
    allowed_symbols: set[str],
    allowed_files: set[str],
) -> tuple[LLMImpactReport, List[str]]:
    """Reject unsupported symbol or file claims from an LLM-generated report."""
    warnings: List[str] = list(report.evidence_warnings)
    normalized_files = {f.replace("\\", "/").strip() for f in allowed_files if f}

    valid_cited: List[str] = []
    for sym in report.cited_symbols:
        if sym in allowed_symbols:
            valid_cited.append(sym)
        else:
            warnings.append(f"Rejected unsupported cited symbol: '{sym}'")

    valid_components: List[ComponentRiskExplanation] = []
    for comp in report.affected_components:
        norm_path = (comp.file_path or "").replace("\\", "/").strip()
        if comp.symbol_name not in allowed_symbols:
            warnings.append(f"Rejected unsupported component symbol: '{comp.symbol_name}'")
            continue
        if norm_path and normalized_files and norm_path not in normalized_files:
            warnings.append(f"Rejected unsupported file path '{comp.file_path}' for symbol '{comp.symbol_name}'")
            continue
        valid_components.append(comp)

    cleaned = report.model_copy(
        update={
            "cited_symbols": valid_cited,
            "affected_components": valid_components,
            "evidence_warnings": warnings,
        }
    )
    return cleaned, warnings


class BaseLLMProvider(ABC):
    """Abstract base class for LLM inference providers."""

    @abstractmethod
    def generate_impact_explanation(
        self,
        modified_symbols: List[Dict[str, Any]],
        affected_components: List[Dict[str, Any]],
        semantic_matches: List[Dict[str, Any]],
        recommended_tests: List[Dict[str, Any]],
    ) -> LLMImpactReport:
        pass


class MockReasoningLLMProvider(BaseLLMProvider):
    """Deterministic, offline reasoning provider.

    Synthesizes evidence-backed natural language explanations directly from
    AST call paths, blast-radius metrics, and semantic similarity scores.
    Guarantees zero hallucinations and reproducible test execution.
    """

    def generate_impact_explanation(
        self,
        modified_symbols: List[Dict[str, Any]],
        affected_components: List[Dict[str, Any]],
        semantic_matches: List[Dict[str, Any]],
        recommended_tests: List[Dict[str, Any]],
    ) -> LLMImpactReport:
        if not modified_symbols:
            return LLMImpactReport(
                modified_symbol="None",
                file_path="",
                risk_level="low",
                analysis_explanation="No modified symbols detected in the code change.",
                affected_components=[],
                suggested_verification=["Run full standard repository test suite."],
                cited_symbols=[],
            )

        primary_mod = modified_symbols[0]
        mod_name = primary_mod.get("name", "unknown")
        mod_file = primary_mod.get("file", "")

        # Determine overall risk level
        has_high = any(c.get("risk_level") == "high" for c in affected_components)
        has_medium = any(c.get("risk_level") == "medium" for c in affected_components)
        overall_risk = "high" if has_high else ("medium" if has_medium else "low")

        # Build component explanations
        comp_exps: List[ComponentRiskExplanation] = []
        cited: List[str] = [mod_name]

        for c in affected_components:
            name = c.get("symbol_name", "")
            fpath = c.get("file_path", "")
            risk = c.get("risk_level", "low")
            path = c.get("path", [])
            cited.append(name)

            start_line = c.get("start_line")
            end_line = c.get("end_line")
            line_range = f"L{start_line}-L{end_line}" if start_line and end_line else ""
            rel_source = c.get("relationship_source", "CONFIRMED_STATIC")

            if c.get("distance", 1) == 1:
                explanation = f"Directly invokes '{mod_name}'. Changes to parameters, return values, or side-effects will immediately impact this function."
            else:
                call_chain = " -> ".join(path) if path else f"{mod_name} -> {name}"
                explanation = f"Transitively affected through call chain ({call_chain}). May experience regressions if data contracts change."

            comp_exps.append(
                ComponentRiskExplanation(
                    symbol_name=name,
                    file_path=fpath,
                    line_range=line_range,
                    relationship_source=rel_source,
                    risk_level=risk,
                    explanation=explanation,
                    evidence_path=path,
                )
            )

        # Suggested verifications
        verifications: List[str] = []
        uncertainty_notes: List[str] = []
        for t in recommended_tests:
            tname = t.get("symbol_name", "")
            if tname:
                cited.append(tname)
                verifications.append(f"Execute unit test '{tname}' to verify behavior.")

        for s in semantic_matches:
            sname = s.get("symbol_name", "")
            if sname and sname not in cited:
                cited.append(sname)
                verifications.append(
                    f"Verify SEMANTIC_CANDIDATE '{sname}' ({s.get('file_path', '')}) for contract compatibility."
                )

        if semantic_matches:
            uncertainty_notes.append(
                f"{len(semantic_matches)} semantic candidate(s) were retrieved via vector similarity and are NOT confirmed static call-graph dependencies."
            )

        if not verifications:
            verifications.append(f"Add regression test cases covering modified function '{mod_name}'.")

        # General summary explanation matching blueprint Section 9
        summary = (
            f"The modified function '{mod_name}' is called directly or transitively by {len(affected_components)} "
            f"confirmed downstream component(s). The change may alter calculation semantics or execution flows."
        )

        return LLMImpactReport(
            modified_symbol=mod_name,
            file_path=mod_file,
            risk_level=overall_risk,
            analysis_explanation=summary,
            affected_components=comp_exps,
            suggested_verification=verifications,
            cited_symbols=list(dict.fromkeys(cited)),
            uncertainty_notes=uncertainty_notes,
            provider_used="deterministic",
        )


def _collect_allowed_evidence(
    modified_symbols: List[Dict[str, Any]],
    affected_components: List[Dict[str, Any]],
    semantic_matches: List[Dict[str, Any]],
    recommended_tests: List[Dict[str, Any]],
) -> tuple[set[str], set[str]]:
    allowed_symbols: set[str] = set()
    allowed_files: set[str] = set()
    for item in modified_symbols:
        if item.get("name"):
            allowed_symbols.add(str(item["name"]))
        if item.get("symbol_name"):
            allowed_symbols.add(str(item["symbol_name"]))
        if item.get("file"):
            allowed_files.add(str(item["file"]))
        if item.get("file_path"):
            allowed_files.add(str(item["file_path"]))
    for group in (affected_components, semantic_matches, recommended_tests):
        for item in group:
            if item.get("symbol_name"):
                allowed_symbols.add(str(item["symbol_name"]))
            if item.get("file_path"):
                allowed_files.add(str(item["file_path"]))
    return allowed_symbols, allowed_files


def _build_impact_prompt(
    modified_symbols: List[Dict[str, Any]],
    affected_components: List[Dict[str, Any]],
    semantic_matches: List[Dict[str, Any]],
    recommended_tests: List[Dict[str, Any]],
) -> str:
    """Format standard ChangeRadar impact analysis prompt."""
    return f"""You are ChangeRadar, an expert code impact analysis system.
Analyze the following code change evidence and output strict JSON adhering to this schema:
{{
  "modified_symbol": string,
  "file_path": string,
  "risk_level": "high" | "medium" | "low",
  "analysis_explanation": string,
  "affected_components": [
    {{"symbol_name": string, "file_path": string, "line_range": string, "relationship_source": "CONFIRMED_STATIC" | "SEMANTIC_CANDIDATE", "risk_level": string, "explanation": string, "evidence_path": [string]}}
  ],
  "suggested_verification": [string],
  "cited_symbols": [string],
  "uncertainty_notes": [string]
}}

RULES:
1. Cite ONLY symbols and file paths present in EVIDENCE below. Do NOT invent symbols or files.
2. Include exact file_path and line_range (e.g. "L10-L25") when available in EVIDENCE.
3. Clearly distinguish CONFIRMED_STATIC dependencies from SEMANTIC_CANDIDATE vector matches.
4. State uncertainty in uncertainty_notes when semantic matches lack static call-graph confirmation or context is incomplete.

EVIDENCE:
Modified symbols: {json.dumps(modified_symbols)}
Confirmed static dependents (CONFIRMED_STATIC): {json.dumps(affected_components)}
Semantic vector candidates (SEMANTIC_CANDIDATE): {json.dumps(semantic_matches)}
Recommended tests: {json.dumps(recommended_tests)}

Output ONLY valid JSON:
"""


def _extract_json_from_text(raw_text: str) -> Dict[str, Any]:
    """Parse JSON from model output, handling potential markdown code blocks and preamble text."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = text.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            snippet = text[start : end + 1]
            return json.loads(snippet)
        raise


def get_llm_provider(
    db: Any = None,
    provider_kind: Optional[str] = None,
    host: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
) -> BaseLLMProvider:
    """Return deterministic rule-based impact explanation provider.

    External cloud/local LLM providers (Gemini, Ollama) have been removed in favor of
    strictly deterministic, evidence-backed impact assessments with zero hallucinations.
    """
    return MockReasoningLLMProvider()
