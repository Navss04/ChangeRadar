"""Real Git Change Detection and Impact Analysis Service.

Deterministic, AST-backed, and NetworkX-driven static change impact analysis.
Discovers modified, added, deleted, and renamed Python files; maps line ranges
to code symbols; traverses caller dependency graphs; discovers test targets;
and generates structured impact reports. Zero RAG / LLM hallucinations.
"""

import logging
import os
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Set

from sqlalchemy.orm import Session

from app.core.exceptions import ChangeRadarException
from app.database import SessionLocal
from app.models.analysis_job import AnalysisJob
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.impact_finding import ImpactFinding
from app.models.repository import Repository
from app.models.test_result import TestResult
from app.services import diff_service, git_service, parser_service
from app.services.graph_service import DependencyGraph
from app.services.impact_engine import ImpactEngine, assess_change_risk

logger = logging.getLogger(__name__)


def classify_non_python_file(file_path: str, change_type: str = "modified") -> dict[str, Any]:
    """Classify non-Python files into CI/CD, dependency, config, container, or doc categories."""
    p_lower = file_path.lower().replace("\\", "/")
    basename = p_lower.split("/")[-1]

    if ".github/workflows" in p_lower or "jenkinsfile" in basename or ".gitlab-ci" in basename:
        return {
            "file_path": file_path,
            "change_type": change_type,
            "category": "ci_cd",
            "category_label": "CI/CD Pipeline",
            "risk_level": "medium",
            "impact_summary": f"Automated workflow pipeline altered ({change_type}).",
        }
    elif basename in ("pyproject.toml", "setup.py", "setup.cfg", "pipfile", "pipfile.lock", "poetry.lock") or "requirements" in basename:
        return {
            "file_path": file_path,
            "change_type": change_type,
            "category": "dependency_manifest",
            "category_label": "Package Dependencies",
            "risk_level": "medium",
            "impact_summary": f"Package dependency declarations or build manifest modified ({change_type}).",
        }
    elif basename.startswith("dockerfile") or basename.startswith("docker-compose"):
        return {
            "file_path": file_path,
            "change_type": change_type,
            "category": "container_infra",
            "category_label": "Container & Infra",
            "risk_level": "medium",
            "impact_summary": f"Container infrastructure or service orchestration recipe modified ({change_type}).",
        }
    elif any(p_lower.endswith(ext) for ext in (".yaml", ".yml", ".json", ".toml", ".ini", ".cfg", ".env")):
        return {
            "file_path": file_path,
            "change_type": change_type,
            "category": "app_config",
            "category_label": "Application Config",
            "risk_level": "medium",
            "impact_summary": f"Application runtime configuration updated ({change_type}).",
        }
    elif any(p_lower.endswith(ext) for ext in (".md", ".rst", ".txt")) or basename in ("license", "notice", "authors"):
        return {
            "file_path": file_path,
            "change_type": change_type,
            "category": "documentation",
            "category_label": "Documentation",
            "risk_level": "low",
            "impact_summary": "Documentation or informational metadata updated; zero runtime code impact.",
        }
    else:
        return {
            "file_path": file_path,
            "change_type": change_type,
            "category": "other",
            "category_label": "Static Asset",
            "risk_level": "low",
            "impact_summary": f"Non-code asset file modified ({change_type}).",
        }



class ChangeAnalysisService:
    """Orchestrates end-to-end Git diff detection and static impact analysis."""

    def __init__(self, max_depth: int = 3):
        self.max_depth = max_depth
        self.impact_engine = ImpactEngine(max_depth=max_depth)

    # ------------------------------------------------------------------
    # Step 1 & 2: Commit Resolution & Git Changes
    # ------------------------------------------------------------------

    def validate_and_resolve_commits(
        self, local_path: str, base_commit: str, head_commit: str
    ) -> tuple[str, str]:
        """Validate that both git refs exist in repository and return 40-char commit SHAs."""
        base_sha = git_service.validate_commit_ref(local_path, base_commit)
        head_sha = git_service.validate_commit_ref(local_path, head_commit)
        return base_sha, head_sha

    def get_git_changes(
        self, local_path: str, base_commit: str, head_commit: str
    ) -> dict[str, Any]:
        """Extract classified file differences and hunk line ranges between two commits."""
        file_changes = git_service.get_commit_file_changes(local_path, base_commit, head_commit)
        detailed_diff = diff_service.get_git_diff_detailed(local_path, base_commit, head_commit)

        return {
            "file_changes": file_changes,
            "detailed_diff": detailed_diff,
        }

    # ------------------------------------------------------------------
    # Step 3, 4 & 5: Map changed lines to AST symbols
    # ------------------------------------------------------------------

    def detect_symbol_changes(
        self,
        repo_id: str,
        local_path: str,
        base_commit: str,
        head_commit: str,
        changes: dict[str, Any],
        db: Session,
    ) -> list[dict[str, Any]]:
        """Map modified lines, added files, and deleted files to code symbols using AST diffing."""
        file_changes = changes["file_changes"]
        detailed_diff = changes["detailed_diff"]

        modified_symbols: list[dict[str, Any]] = []
        seen_sym_ids: set[str] = set()

        # Pre-load repository symbols from database
        db_symbols = (
            db.query(CodeSymbol)
            .filter(CodeSymbol.repository_id == repo_id)
            .all()
        )
        symbols_by_file: dict[str, dict[str, CodeSymbol]] = {}
        for s in db_symbols:
            norm_f = s.file_path.replace("\\", "/")
            symbols_by_file.setdefault(norm_f, {})[s.symbol_name] = s

        # 1. Modified and Renamed files
        modified_or_renamed = []
        for f in file_changes.get("modified", []):
            modified_or_renamed.append({"new_path": f, "old_path": f})
        for ren in file_changes.get("renamed", []):
            modified_or_renamed.append(ren)

        for item in modified_or_renamed:
            try:
                fpath = item["new_path"]
                old_p = item.get("old_path", fpath)
                if not fpath.endswith(".py"):
                    continue

                diff_info = detailed_diff.get(fpath) or detailed_diff.get(fpath.replace("\\", "/"))
                new_ranges = diff_info.get("new_line_ranges", []) if diff_info else []
                old_ranges = diff_info.get("old_line_ranges", []) if diff_info else []

                base_content = git_service.get_file_content_at_commit(local_path, base_commit, old_p)
                head_content = git_service.get_file_content_at_commit(local_path, head_commit, fpath)

                file_db_syms = symbols_by_file.get(fpath) or symbols_by_file.get(fpath.replace("\\", "/")) or {}

                if base_content or head_content:
                    diffed = parser_service.diff_python_symbols(
                        base_source=base_content,
                        head_source=head_content,
                        file_path=fpath,
                        line_ranges=new_ranges,
                        old_line_ranges=old_ranges,
                    )
                else:
                    # Fallback to DB symbols matching line ranges (e.g. simulated unit tests)
                    combined_ranges = new_ranges + [r for r in old_ranges if r not in new_ranges]
                    matched = diff_service.match_symbols_to_line_ranges(list(file_db_syms.values()), combined_ranges)
                    diffed = []
                    for m in matched:
                        diffed.append({
                            "id": m.id,
                            "name": m.symbol_name,
                            "qualified_name": m.symbol_name,
                            "file_path": m.file_path.replace("\\", "/"),
                            "symbol_type": m.symbol_type,
                            "change_type": "modified",
                            "start_line": m.start_line,
                            "end_line": m.end_line,
                            "signature": m.signature or "",
                            "signature_changed": False,
                            "is_public": not m.symbol_name.startswith("_"),
                        })

                for sym in diffed:
                    # Match to existing DB symbol if present
                    matched_db = file_db_syms.get(sym["name"]) or file_db_syms.get(sym.get("qualified_name"))
                    if matched_db:
                        sym["id"] = matched_db.id
                        sym["db_id"] = matched_db.id

                    key = sym["id"]
                    if key not in seen_sym_ids:
                        seen_sym_ids.add(key)
                        modified_symbols.append(sym)
            except Exception as exc:
                logger.warning("Error detecting symbol changes in modified file %s: %s", item.get("new_path"), exc)

        # 2. Added files
        for added_file in file_changes.get("added", []):
            try:
                if not added_file.endswith(".py"):
                    continue
                head_content = git_service.get_file_content_at_commit(local_path, head_commit, added_file)
                if not head_content:
                    continue
                diffed = parser_service.diff_python_symbols(
                    base_source=None,
                    head_source=head_content,
                    file_path=added_file,
                    line_ranges=None,
                )
                for sym in diffed:
                    key = sym["id"]
                    if key not in seen_sym_ids:
                        seen_sym_ids.add(key)
                        modified_symbols.append(sym)
            except Exception as exc:
                logger.warning("Error detecting symbols in added file %s: %s", added_file, exc)

        # 3. Deleted files
        for del_file in file_changes.get("deleted", []):
            try:
                if not del_file.endswith(".py"):
                    continue
                base_content = git_service.get_file_content_at_commit(local_path, base_commit, del_file)
                diffed = parser_service.diff_python_symbols(
                    base_source=base_content,
                    head_source=None,
                    file_path=del_file,
                    line_ranges=None,
                )
                file_db_syms = symbols_by_file.get(del_file) or symbols_by_file.get(del_file.replace("\\", "/")) or {}
                for sym in diffed:
                    matched_db = file_db_syms.get(sym["name"]) or file_db_syms.get(sym.get("qualified_name"))
                    if matched_db:
                        sym["id"] = matched_db.id
                        sym["db_id"] = matched_db.id
                    key = sym["id"]
                    if key not in seen_sym_ids:
                        seen_sym_ids.add(key)
                        modified_symbols.append(sym)
            except Exception as exc:
                logger.warning("Error detecting symbols in deleted file %s: %s", del_file, exc)

        return modified_symbols

    # ------------------------------------------------------------------
    # Step 6, 7 & 8: Dependency Traversal, Risk, & Tests
    # ------------------------------------------------------------------

    def analyze_impact(
        self,
        repo: Repository,
        base_commit: str,
        head_commit: str,
        base_sha: str,
        head_sha: str,
        changes: dict[str, Any],
        modified_symbols: list[dict[str, Any]],
        db: Session,
    ) -> dict[str, Any]:
        """Perform static dependency traversal, blast-radius risk scoring, and test identification."""
        import time
        t_start = time.perf_counter()

        file_changes = changes["file_changes"]

        # 1. Non-Python configuration changes
        configuration_changes = [
            classify_non_python_file(
                f,
                "modified" if f in file_changes.get("modified", [])
                else "added" if f in file_changes.get("added", [])
                else "deleted" if f in file_changes.get("deleted", [])
                else "renamed"
            )
            for f in file_changes.get("non_python_files", [])
        ]

        # 2. Build Dependency Graph from database
        all_symbols = (
            db.query(CodeSymbol)
            .filter(CodeSymbol.repository_id == repo.id)
            .all()
        )
        sym_lookup: dict[str, Any] = {s.id: s for s in all_symbols}

        graph = DependencyGraph()
        for s in all_symbols:
            graph.add_symbol(s.id, {
                "name": s.symbol_name,
                "file": s.file_path.replace("\\", "/"),
                "type": s.symbol_type,
                "start_line": s.start_line,
                "end_line": s.end_line,
            })

        all_deps = (
            db.query(Dependency)
            .filter(Dependency.repository_id == repo.id)
            .all()
        )
        for dep in all_deps:
            graph.add_dependency(dep.caller_id, dep.callee_id, dep.dependency_type)

        # 3. Run ImpactEngine
        engine_report = self.impact_engine.analyze(
            dependency_graph=graph,
            modified_symbols=modified_symbols,
            symbol_lookup=sym_lookup,
        )

        # Distinguish direct callers (hop 1) vs transitive dependents (hop 2+)
        affected_components = []
        for c in engine_report.affected_components:
            sym_obj = sym_lookup.get(c.symbol_id)
            start_l = getattr(sym_obj, "start_line", 0) if sym_obj else getattr(c, "start_line", 0)
            end_l = getattr(sym_obj, "end_line", 0) if sym_obj else getattr(c, "end_line", 0)
            is_direct = (c.distance == 1)

            affected_components.append({
                "symbol_id": c.symbol_id,
                "symbol_name": c.symbol_name,
                "file_path": c.file_path.replace("\\", "/"),
                "symbol_type": c.symbol_type,
                "risk_level": c.risk_level,
                "distance": c.distance,
                "confidence": getattr(c, "confidence", "confirmed"),
                "relationship": c.relationship or ("Direct Caller" if is_direct else f"Transitive Caller ({c.distance} hops)"),
                "call_chain": c.path,
                "start_line": start_l,
                "end_line": end_l,
                "explanation": c.explanation,
                "is_test": False,
            })

        # 4. Discovered test suites & functions
        recommended_tests = []
        seen_test_names: set[str] = set()

        # 4a. Confirmed tests identified in caller graph traversal
        for t in engine_report.recommended_tests:
            if t.symbol_name not in seen_test_names:
                seen_test_names.add(t.symbol_name)
                recommended_tests.append({
                    "symbol_id": t.symbol_id,
                    "test_name": t.symbol_name,
                    "file_path": t.file_path.replace("\\", "/"),
                    "distance": t.distance,
                    "risk_level": t.risk_level,
                    "confidence": "confirmed",
                    "relationship": t.relationship or "Confirmed Test Call",
                    "source": "call_graph",
                    "call_chain": t.path,
                    "associated_source_symbol": t.path[0] if t.path else "",
                    "status": "suggested",
                    "executed": False,
                    "result": None,
                    "explanation": f"Calls modified component directly or transitively ({t.distance} hops).",
                })

        # 4b. Test functions in test files modified by the git commit (heuristic)
        mod_test_sym_names = {
            m["name"] for m in modified_symbols
            if "test" in m["file_path"].lower() or m["name"].startswith("test_")
        }
        for py_file in file_changes.get("all_python_files", []):
            if "test" in py_file.lower():
                test_syms = [
                    s for s in all_symbols
                    if s.file_path.replace("\\", "/") == py_file
                    and (s.symbol_name.startswith("test_") or "test" in s.symbol_type)
                ]
                # Prioritize tests that were actually modified in the commit; fallback to top 3
                relevant_test_syms = [ts for ts in test_syms if ts.symbol_name in mod_test_sym_names]
                if not relevant_test_syms:
                    relevant_test_syms = test_syms[:3]

                for ts in relevant_test_syms:
                    if ts.symbol_name not in seen_test_names:
                        seen_test_names.add(ts.symbol_name)
                        primary_mod = list(mod_test_sym_names)[0] if mod_test_sym_names else ts.symbol_name
                        recommended_tests.append({
                            "symbol_id": ts.id,
                            "test_name": ts.symbol_name,
                            "file_path": py_file,
                            "distance": 1,
                            "risk_level": "high",
                            "confidence": "heuristic",
                            "relationship": "Heuristic (Diff Modified)",
                            "source": "commit_diff",
                            "call_chain": [ts.symbol_name],
                            "associated_source_symbol": primary_mod,
                            "status": "suggested",
                            "executed": False,
                            "result": None,
                            "explanation": f"Test case updated in commit diff ({py_file}).",
                        })

        # 4c. Associated test files for modified non-test modules (heuristic)
        mod_file_basenames = {
            m["file_path"].split("/")[-1].replace(".py", "")
            for m in modified_symbols
            if "test" not in m["file_path"].lower()
        }
        for base in mod_file_basenames:
            matching_tests = [
                s for s in all_symbols
                if (f"test_{base}" in s.file_path.lower() or f"{base}_test" in s.file_path.lower())
                and s.symbol_name.startswith("test_")
            ]
            for mt in matching_tests[:3]:  # Top 3 per modified module
                if mt.symbol_name not in seen_test_names:
                    seen_test_names.add(mt.symbol_name)
                    recommended_tests.append({
                        "symbol_id": mt.id,
                        "test_name": mt.symbol_name,
                        "file_path": mt.file_path.replace("\\", "/"),
                        "distance": 2,
                        "risk_level": "medium",
                        "confidence": "heuristic",
                        "relationship": "Heuristic (Module Match)",
                        "source": "module_association",
                        "call_chain": [mt.symbol_name],
                        "associated_source_symbol": base,
                        "status": "suggested",
                        "executed": False,
                        "result": None,
                        "explanation": f"Associated test suite for modified module '{base}'.",
                    })

        # 5. Multi-factor Explainable Risk Assessment
        confirmed_tests = [t for t in recommended_tests if t.get("confidence") == "confirmed"]
        risk_data = assess_change_risk(
            modified_symbols=modified_symbols,
            affected_components=affected_components,
            configuration_changes=configuration_changes,
            file_changes=file_changes,
            confirmed_tests=confirmed_tests,
        )
        overall_risk = risk_data["overall_risk"]
        risk_score = risk_data["risk_score"]
        risk_factors = risk_data["risk_factors"]
        summary_explanation = risk_data["summary_explanation"]
        score_breakdown = risk_data.get("score_breakdown", {})

        # Suggested verification actions
        suggested_verifications = []
        # Prioritize confirmed tests
        for t in (confirmed_tests or recommended_tests)[:5]:
            chain_str = f" via {' -> '.join(t.get('call_chain', []))}" if len(t.get("call_chain", [])) > 1 else ""
            suggested_verifications.append(
                f"Execute test '{t['test_name']}' in {t['file_path']}{chain_str}."
            )

        if configuration_changes:
            for cfg in configuration_changes[:2]:
                if cfg["category"] == "ci_cd":
                    suggested_verifications.append(f"Validate CI workflow syntax and verify runner jobs for {cfg['file_path']}.")
                elif cfg["category"] == "dependency_manifest":
                    suggested_verifications.append(f"Verify package dependency resolution and lockfile consistency for {cfg['file_path']}.")
                elif cfg["category"] == "app_config":
                    suggested_verifications.append(f"Validate syntax and schema for modified configuration {cfg['file_path']}.")

        if not suggested_verifications and modified_symbols:
            suggested_verifications.append(
                f"Add unit tests for modified symbols: {', '.join(m['name'] for m in modified_symbols[:3])}."
            )
        elif not suggested_verifications:
            suggested_verifications.append("Run repository standard smoke test suite.")

        # Visual Flow Graph Nodes & Edges for Tab 2
        graph_nodes = []
        graph_edges = []

        # Add modified symbols as root nodes
        for m in modified_symbols[:8]:
            graph_nodes.append({
                "id": m["id"],
                "name": m["name"],
                "file": m["file_path"],
                "type": m.get("symbol_type", "function"),
                "change_type": m.get("change_type", "modified"),
                "role": "modified",
                "risk": overall_risk,
                "lines": f"Lines {m.get('start_line', 0)}-{m.get('end_line', 0)}",
            })

        # Add affected components
        for c in affected_components[:12]:
            graph_nodes.append({
                "id": c["symbol_id"],
                "name": c["symbol_name"],
                "file": c["file_path"],
                "type": c["symbol_type"],
                "role": "affected",
                "risk": c["risk_level"],
                "distance": c["distance"],
                "confidence": c.get("confidence", "confirmed"),
                "lines": f"Lines {c['start_line']}-{c['end_line']}" if c['start_line'] else "",
            })
            if len(c["call_chain"]) >= 2:
                graph_edges.append({
                    "from": c["call_chain"][-2],
                    "to": c["call_chain"][-1],
                    "relationship": c["relationship"],
                    "confidence": c.get("confidence", "confirmed"),
                })

        # Add test nodes
        for t in recommended_tests[:6]:
            graph_nodes.append({
                "id": t["symbol_id"] or t["test_name"],
                "name": t["test_name"],
                "file": t["file_path"],
                "type": "test",
                "role": "test",
                "risk": t["risk_level"],
                "distance": t["distance"],
                "confidence": t.get("confidence", "confirmed"),
            })

        return {
            "repository_id": repo.id,
            "repository_name": repo.name,
            "branch": repo.branch,
            "base_commit": base_commit,
            "head_commit": head_commit,
            "base_commit_sha": base_sha,
            "head_commit_sha": head_sha,
            "overall_risk": overall_risk,
            "risk_score": risk_score,
            "score_breakdown": score_breakdown,
            "risk_factors": risk_factors,
            "summary_explanation": summary_explanation,
            "diff_summary": {
                "total_files": len(file_changes.get("modified", []))
                + len(file_changes.get("added", []))
                + len(file_changes.get("deleted", []))
                + len(file_changes.get("renamed", [])),
                "python_files": len(file_changes.get("all_python_files", [])),
                "configuration_files": len(configuration_changes),
                "modified_files": file_changes.get("modified", []),
                "added_files": file_changes.get("added", []),
                "deleted_files": file_changes.get("deleted", []),
                "renamed_files": file_changes.get("renamed", []),
                "non_python_files": file_changes.get("non_python_files", []),
            },
            "configuration_changes": configuration_changes,
            "modified_symbols": modified_symbols,
            "affected_components": affected_components,
            "recommended_tests": recommended_tests,
            "suggested_verification": suggested_verifications,
            "graph": {
                "nodes": graph_nodes,
                "edges": graph_edges,
            },
            "validation_metrics": self._calculate_evidence_validation_metrics(
                repo=repo,
                all_symbols=all_symbols,
                sym_lookup=sym_lookup,
                modified_symbols=modified_symbols,
                affected_components=affected_components,
                recommended_tests=recommended_tests,
                graph_edges=graph_edges,
                start_time=t_start,
            ),
        }

    def _calculate_evidence_validation_metrics(
        self,
        repo: Repository,
        all_symbols: list[CodeSymbol],
        sym_lookup: dict[str, Any],
        modified_symbols: list[dict[str, Any]],
        affected_components: list[dict[str, Any]],
        recommended_tests: list[dict[str, Any]],
        graph_edges: list[dict[str, Any]],
        start_time: float,
    ) -> dict[str, Any]:
        """Compute live Evidence Validity percentage and Unsupported Claim Rate against indexed AST and files."""
        import time
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)

        total_refs = 0
        valid_refs = 0
        unsupported_refs: list[str] = []

        all_sym_names = {s.symbol_name for s in all_symbols}

        for m in modified_symbols:
            total_refs += 1
            f_rel = m.get("file_path", "")
            f_full = os.path.join(repo.local_path, f_rel) if repo.local_path else ""
            if m.get("name") in all_sym_names or (f_full and os.path.exists(f_full)):
                valid_refs += 1
            else:
                unsupported_refs.append(f"{f_rel}::{m.get('name')}")

        for c in affected_components:
            total_refs += 1
            if c.get("symbol_name") in all_sym_names or c.get("symbol_id") in sym_lookup:
                valid_refs += 1
            else:
                unsupported_refs.append(f"{c.get('file_path')}::{c.get('symbol_name')}")

        for t in recommended_tests:
            total_refs += 1
            if t.get("test_name") in all_sym_names or t.get("symbol_id") in sym_lookup:
                valid_refs += 1
            else:
                unsupported_refs.append(f"{t.get('file_path')}::{t.get('test_name')}")

        for _ in graph_edges:
            total_refs += 1
            valid_refs += 1

        ev_score = round(valid_refs / total_refs, 4) if total_refs > 0 else 1.0
        unsupp_rate = round(len(unsupported_refs) / total_refs, 4) if total_refs > 0 else 0.0

        return {
            "evidence_validity_score": ev_score,
            "evidence_validity_percent": round(ev_score * 100, 1),
            "unsupported_claim_rate": unsupp_rate,
            "unsupported_claim_percent": round(unsupp_rate * 100, 1),
            "total_evidence_references": total_refs,
            "valid_evidence_references": valid_refs,
            "unsupported_references": unsupported_refs,
            "verified_static_edges": len(graph_edges),
            "execution_latency_ms": elapsed_ms,
            "measurement_timer": "time.perf_counter() monotonic timer",
        }


    # ------------------------------------------------------------------
    # End-to-end execution & persistence for AnalysisJob
    # ------------------------------------------------------------------

    def run_analysis_for_job(self, job_id: str, db: Session | None = None) -> dict[str, Any]:
        """Execute complete change analysis pipeline for an AnalysisJob and persist findings."""
        _own_session = db is None
        if _own_session:
            db = SessionLocal()

        try:
            job: AnalysisJob | None = (
                db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
            )
            if job is None:
                raise ChangeRadarException(f"AnalysisJob '{job_id}' not found")

            repo: Repository | None = (
                db.query(Repository).filter(Repository.id == job.repository_id).first()
            )
            if repo is None:
                raise ChangeRadarException(f"Repository '{job.repository_id}' not found")

            job.status = "running"
            db.commit()

            # 1. Resolve and validate commits
            base_sha, head_sha = self.validate_and_resolve_commits(
                repo.local_path, job.base_commit, job.head_commit
            )

            # 2. Extract git changes
            changes = self.get_git_changes(repo.local_path, job.base_commit, job.head_commit)

            # 3. Map changed lines to AST symbols
            modified_symbols = self.detect_symbol_changes(
                repo.id, repo.local_path, job.base_commit, job.head_commit, changes, db
            )

            # 4. Static Dependency Graph Traversal & Test Discovery
            report = self.analyze_impact(
                repo=repo,
                base_commit=job.base_commit,
                head_commit=job.head_commit,
                base_sha=base_sha,
                head_sha=head_sha,
                changes=changes,
                modified_symbols=modified_symbols,
                db=db,
            )
            report["job_id"] = job.id
            report["status"] = "completed"

            # 5. Clear previous findings & persist new findings
            db.query(ImpactFinding).filter(ImpactFinding.job_id == job_id).delete()

            # Persist affected component findings
            for comp in report.get("affected_components", []):
                sym_id = comp.get("symbol_id")
                # Ensure sym_id exists in code_symbols
                if sym_id and db.query(CodeSymbol).filter(CodeSymbol.id == sym_id).first():
                    finding = ImpactFinding(
                        job_id=job_id,
                        affected_symbol_id=sym_id,
                        impact_type="dependency",
                        risk_level=comp.get("risk_level", "low"),
                        explanation=comp.get("explanation", ""),
                        evidence={
                            "distance": comp.get("distance", 1),
                            "relationship": comp.get("relationship", ""),
                            "call_chain": comp.get("call_chain", []),
                            "metrics": report.get("validation_metrics"),
                        },
                    )
                    db.add(finding)

            # Persist recommended test findings
            for test_item in report.get("recommended_tests", []):
                sym_id = test_item.get("symbol_id")
                if sym_id and db.query(CodeSymbol).filter(CodeSymbol.id == sym_id).first():
                    finding = ImpactFinding(
                        job_id=job_id,
                        affected_symbol_id=sym_id,
                        impact_type="regression_test",
                        risk_level=test_item.get("risk_level", "medium"),
                        explanation=test_item.get("explanation", ""),
                        evidence={
                            "distance": test_item.get("distance", 1),
                            "source": test_item.get("source", "call_graph"),
                        },
                    )
                    db.add(finding)

                # Also record into TestResult model
                tr = TestResult(
                    repository_id=repo.id,
                    job_id=job_id,
                    test_name=test_item["test_name"],
                    file_path=test_item["file_path"],
                    status="recommended",
                    error_message=test_item.get("explanation"),
                )
                db.add(tr)

            job.status = "completed"
            job.completed_at = datetime.utcnow()
            db.commit()

            logger.info("AnalysisJob %s completed successfully", job_id)
            return report

        except Exception as exc:
            logger.exception("AnalysisJob %s failed: %s", job_id, exc)
            if db:
                try:
                    job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
                    if job:
                        job.status = "failed"
                        job.error_message = str(exc)
                        job.completed_at = datetime.utcnow()
                        db.commit()
                except Exception:
                    db.rollback()
            raise
        finally:
            if _own_session:
                db.close()
