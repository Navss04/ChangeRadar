"""Stateful Change Impact Analysis Workflow (LangGraph-compatible state transition pipeline)."""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from sqlalchemy.orm import Session

from app.models.code_chunk import CodeChunk
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.services.diff_service import match_symbols_to_line_ranges
from app.services.graph_service import DependencyGraph
from app.services.impact_engine import ImpactEngine
from app.services.llm_service import BaseLLMProvider, LLMImpactReport, get_llm_provider
from app.services.retrieval_service import RetrievalService
from app.services.validator_service import EvidenceValidator, ValidationResult

logger = logging.getLogger(__name__)


@dataclass
class WorkflowState:
    """State object passed through each stage of the analysis pipeline."""
    repo_id: str
    base_commit: str
    head_commit: str
    diff_ranges: Dict[str, List[tuple[int, int]]] = field(default_factory=dict)
    modified_symbols: List[Dict[str, Any]] = field(default_factory=list)
    static_affected: List[Dict[str, Any]] = field(default_factory=list)
    recommended_tests: List[Dict[str, Any]] = field(default_factory=list)
    semantic_matches: List[Dict[str, Any]] = field(default_factory=list)
    llm_report: Optional[LLMImpactReport] = None
    validation: Optional[ValidationResult] = None
    final_output: Dict[str, Any] = field(default_factory=dict)


class ChangeImpactWorkflow:
    """Multi-stage orchestration workflow for code change impact analysis.

    Pipeline stages:
    1. detect_changes: maps git diff ranges to AST symbols
    2. analyze_dependencies: blast-radius traversal on dependency graph
    3. semantic_retrieval: vector search for implicit components & tests
    4. llm_reasoning: synthesized risk assessment & verification suggestions
    5. validate_evidence: audit citations against verified code symbols
    6. format_output: construct final structured report
    """

    def __init__(
        self,
        llm_provider: Optional[BaseLLMProvider] = None,
        validator: Optional[EvidenceValidator] = None,
    ):
        self.llm_provider = llm_provider or get_llm_provider()
        self.validator = validator or EvidenceValidator()
        self.impact_engine = ImpactEngine(max_depth=3)
        self.retrieval_service = RetrievalService()

    def run(
        self,
        repo_id: str,
        base_commit: str,
        head_commit: str,
        diff_ranges: Dict[str, List[tuple[int, int]]],
        db: Session,
    ) -> Dict[str, Any]:
        """Execute the end-to-end workflow synchronously."""
        state = WorkflowState(
            repo_id=repo_id,
            base_commit=base_commit,
            head_commit=head_commit,
            diff_ranges=diff_ranges,
        )

        # Stage 1: Detect changed AST symbols
        state = self._step_detect_changes(state, db)

        # Stage 2: Dependency Graph Blast-Radius
        state = self._step_analyze_dependencies(state, db)

        # Stage 3: Semantic Retrieval (RAG)
        state = self._step_semantic_retrieval(state, db)

        # Stage 4: LLM Reasoning
        state = self._step_llm_reasoning(state)

        # Stage 5: Evidence Validation Gate
        state = self._step_validate_evidence(state, db)

        # Stage 6: Format Final Report
        state = self._step_format_output(state)

        return state.final_output

    def _step_detect_changes(self, state: WorkflowState, db: Session) -> WorkflowState:
        logger.info("Workflow Stage 1: Detecting modified symbols from diff ranges")
        modified: List[Dict[str, Any]] = []

        for rel_path, ranges in state.diff_ranges.items():
            symbols_in_file = (
                db.query(CodeSymbol)
                .filter(
                    CodeSymbol.repository_id == state.repo_id,
                    CodeSymbol.file_path == rel_path,
                )
                .all()
            )
            matched = match_symbols_to_line_ranges(symbols_in_file, ranges)
            for m in matched:
                modified.append({
                    "id": m.id,
                    "name": m.symbol_name,
                    "file": m.file_path,
                    "type": m.symbol_type,
                    "signature": m.signature or "",
                    "docstring": m.docstring or "",
                })

        state.modified_symbols = modified
        return state

    def _step_analyze_dependencies(self, state: WorkflowState, db: Session) -> WorkflowState:
        logger.info("Workflow Stage 2: Graph blast-radius analysis")
        all_symbols = (
            db.query(CodeSymbol)
            .filter(CodeSymbol.repository_id == state.repo_id)
            .all()
        )
        sym_lookup = {s.id: s for s in all_symbols}

        graph = DependencyGraph()
        for s in all_symbols:
            graph.add_symbol(s.id, {"name": s.symbol_name, "file": s.file_path})

        all_deps = (
            db.query(Dependency)
            .filter(Dependency.repository_id == state.repo_id)
            .all()
        )
        for dep in all_deps:
            graph.add_dependency(dep.caller_id, dep.callee_id, dep.dependency_type)

        # Convert modified symbol dicts to objects for engine
        mod_objects = [sym_lookup[m["id"]] for m in state.modified_symbols if m["id"] in sym_lookup]
        report = self.impact_engine.analyze(graph, mod_objects, sym_lookup)

        state.static_affected = [
            {
                "symbol_id": c.symbol_id,
                "symbol_name": c.symbol_name,
                "file_path": c.file_path,
                "risk_level": c.risk_level,
                "distance": c.distance,
                "path": c.path,
                "explanation": c.explanation,
                "is_test": c.is_test,
            }
            for c in report.affected_components
        ]

        state.recommended_tests = [
            {
                "symbol_id": t.symbol_id,
                "symbol_name": t.symbol_name,
                "file_path": t.file_path,
                "risk_level": t.risk_level,
                "distance": t.distance,
                "path": t.path,
                "explanation": t.explanation,
                "is_test": True,
            }
            for t in report.recommended_tests
        ]

        return state

    def _step_semantic_retrieval(self, state: WorkflowState, db: Session) -> WorkflowState:
        logger.info("Workflow Stage 3: Semantic retrieval for implicit dependencies")
        all_symbols = (
            db.query(CodeSymbol)
            .filter(CodeSymbol.repository_id == state.repo_id)
            .all()
        )
        sym_lookup = {s.id: s for s in all_symbols}

        all_symbol_ids = [s.id for s in all_symbols]
        chunks: List[CodeChunk] = []
        if all_symbol_ids:
            chunks = db.query(CodeChunk).filter(CodeChunk.symbol_id.in_(all_symbol_ids)).all()

        mod_objects = [sym_lookup[m["id"]] for m in state.modified_symbols if m["id"] in sym_lookup]
        static_ids = {c["symbol_id"] for c in state.static_affected} | {t["symbol_id"] for t in state.recommended_tests}

        implicit = self.retrieval_service.find_implicit_dependencies(
            modified_symbols=mod_objects,
            static_affected_ids=static_ids,
            all_chunks=chunks,
            symbol_lookup=sym_lookup,
            top_k=3,
        )

        state.semantic_matches = [
            {
                "symbol_id": r.symbol_id,
                "symbol_name": r.symbol_name,
                "file_path": r.file_path,
                "similarity_score": r.similarity_score,
                "is_test": r.is_test,
            }
            for r in implicit.get("related_components", [])
        ]

        # Merge any semantically retrieved tests into recommended tests
        for t in implicit.get("related_tests", []):
            state.recommended_tests.append({
                "symbol_id": t.symbol_id,
                "symbol_name": t.symbol_name,
                "file_path": t.file_path,
                "risk_level": "medium",
                "distance": 0,
                "path": [t.symbol_name],
                "explanation": f"Semantically related test suite (similarity {t.similarity_score}).",
                "is_test": True,
            })

        return state

    def _step_llm_reasoning(self, state: WorkflowState) -> WorkflowState:
        logger.info("Workflow Stage 4: Synthesizing LLM impact assessment")
        report = self.llm_provider.generate_impact_explanation(
            modified_symbols=state.modified_symbols,
            affected_components=state.static_affected,
            semantic_matches=state.semantic_matches,
            recommended_tests=state.recommended_tests,
        )
        state.llm_report = report
        return state

    def _step_validate_evidence(self, state: WorkflowState, db: Session) -> WorkflowState:
        logger.info("Workflow Stage 5: Validating evidence against known codebase symbols")
        known_symbols: Set[str] = {
            s[0]
            for s in db.query(CodeSymbol.symbol_name)
            .filter(CodeSymbol.repository_id == state.repo_id)
            .all()
        }

        if state.llm_report:
            val_res = self.validator.validate(state.llm_report, known_symbols)
            state.validation = val_res
        return state

    def _step_format_output(self, state: WorkflowState) -> WorkflowState:
        logger.info("Workflow Stage 6: Formatting final change impact report")
        sanitized = state.validation.sanitized_report if state.validation else state.llm_report

        state.final_output = {
            "modified_symbol": sanitized.modified_symbol if sanitized else "None",
            "file_path": sanitized.file_path if sanitized else "",
            "risk_level": sanitized.risk_level if sanitized else "low",
            "analysis_explanation": sanitized.analysis_explanation if sanitized else "",
            "affected_components": [
                {
                    "symbol_name": c.symbol_name,
                    "file_path": c.file_path,
                    "risk_level": c.risk_level,
                    "explanation": c.explanation,
                }
                for c in (sanitized.affected_components if sanitized else [])
            ],
            "suggested_verification": sanitized.suggested_verification if sanitized else [],
            "validation_metrics": {
                "evidence_validity_score": state.validation.evidence_validity_score if state.validation else 1.0,
                "unsupported_claim_rate": state.validation.unsupported_claim_rate if state.validation else 0.0,
                "unsupported_claims": state.validation.unsupported_symbols if state.validation else [],
            },
        }
        return state
