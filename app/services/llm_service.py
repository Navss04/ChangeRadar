"""LLM Reasoning Service: generates structured, evidence-backed impact assessments."""

import json
import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class ComponentRiskExplanation(BaseModel):
    symbol_name: str
    file_path: str = ""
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

            if c.get("distance", 1) == 1:
                explanation = f"Directly invokes '{mod_name}'. Changes to parameters, return values, or side-effects will immediately impact this function."
            else:
                call_chain = " -> ".join(path) if path else f"{mod_name} -> {name}"
                explanation = f"Transitively affected through call chain ({call_chain}). May experience regressions if data contracts change."

            comp_exps.append(
                ComponentRiskExplanation(
                    symbol_name=name,
                    file_path=fpath,
                    risk_level=risk,
                    explanation=explanation,
                    evidence_path=path,
                )
            )

        # Suggested verifications
        verifications: List[str] = []
        for t in recommended_tests:
            tname = t.get("symbol_name", "")
            if tname:
                cited.append(tname)
                verifications.append(f"Execute unit test '{tname}' to verify behavior.")

        for s in semantic_matches:
            sname = s.get("symbol_name", "")
            if sname and sname not in cited:
                cited.append(sname)
                verifications.append(f"Verify semantically related component '{sname}' for contract compatibility.")

        if not verifications:
            verifications.append(f"Add regression test cases covering modified function '{mod_name}'.")

        # General summary explanation matching blueprint Section 9
        summary = (
            f"The modified function '{mod_name}' is called directly or transitively by {len(affected_components)} "
            f"downstream component(s). The change may alter calculation semantics or execution flows."
        )

        return LLMImpactReport(
            modified_symbol=mod_name,
            file_path=mod_file,
            risk_level=overall_risk,
            analysis_explanation=summary,
            affected_components=comp_exps,
            suggested_verification=verifications,
            cited_symbols=list(dict.fromkeys(cited)),
        )


class OllamaLLMProvider(BaseLLMProvider):
    """Ollama local inference provider using open-source models (e.g. llama3, mistral, qwen)."""

    def __init__(self, host: str = "http://localhost:11434", model: str = "llama3:latest"):
        self.host = host
        self.model = model

    def generate_impact_explanation(
        self,
        modified_symbols: List[Dict[str, Any]],
        affected_components: List[Dict[str, Any]],
        semantic_matches: List[Dict[str, Any]],
        recommended_tests: List[Dict[str, Any]],
    ) -> LLMImpactReport:
        import httpx

        prompt = f"""You are ChangeRadar, an expert code impact analysis system.
Analyze the following code change evidence and output strict JSON adhering to this schema:
{{
  "modified_symbol": string,
  "file_path": string,
  "risk_level": "high" | "medium" | "low",
  "analysis_explanation": string,
  "affected_components": [
    {{"symbol_name": string, "file_path": string, "risk_level": string, "explanation": string, "evidence_path": [string]}}
  ],
  "suggested_verification": [string],
  "cited_symbols": [string]
}}

EVIDENCE:
Modified symbols: {json.dumps(modified_symbols)}
Direct and transitive dependents: {json.dumps(affected_components)}
Semantic matches: {json.dumps(semantic_matches)}
Recommended tests: {json.dumps(recommended_tests)}

Output ONLY valid JSON:
"""
        try:
            resp = httpx.post(
                f"{self.host}/api/generate",
                json={"model": self.model, "prompt": prompt, "format": "json", "stream": False},
                timeout=30.0,
            )
            if resp.status_code == 200:
                data = resp.json().get("response", "{}")
                parsed = json.loads(data)
                return LLMImpactReport(**parsed)
        except Exception as exc:
            logger.warning("Ollama generation failed (%s); falling back to rule-based reasoner", exc)

        # Fallback
        return MockReasoningLLMProvider().generate_impact_explanation(
            modified_symbols, affected_components, semantic_matches, recommended_tests
        )


def get_llm_provider() -> BaseLLMProvider:
    """Return configured LLM provider, defaulting to deterministic reasoner for offline/local stability."""
    return MockReasoningLLMProvider()
