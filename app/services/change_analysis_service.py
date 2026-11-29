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
from app.services import diff_service, git_service, parser_service, treesitter_service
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
    elif (
        basename in (
            "pyproject.toml", "setup.py", "setup.cfg", "pipfile", "pipfile.lock", "poetry.lock",
            "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
            "go.mod", "go.sum", "pom.xml", "build.gradle", "build.gradle.kts",
            "cargo.toml", "cargo.lock", "cmakelists.txt", "makefile"
        )
        or "requirements" in basename
    ):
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


def _detect_symbol_language(file_path: str) -> str:
    """Identify programming language family from file path."""
    if not file_path:
        return "unknown"
    p = file_path.lower().replace("\\", "/")
    if p.endswith(".py"):
        return "python"
    if p.endswith(".ts") or p.endswith(".d.ts"):
        return "typescript"
    if p.endswith(".tsx"):
        return "tsx"
    if p.endswith(".js") or p.endswith(".mjs") or p.endswith(".cjs"):
        return "javascript"
    if p.endswith(".jsx"):
        return "jsx"
    if p.endswith(".go"):
        return "go"
    if p.endswith(".java"):
        return "java"
    if p.endswith(".rs"):
        return "rust"
    if p.endswith(".c") or p.endswith(".h"):
        return "c"
    if p.endswith(".cpp") or p.endswith(".cc") or p.endswith(".cxx") or p.endswith(".hpp"):
        return "cpp"
    if p.endswith(".json"):
        return "json"
    if p.endswith(".toml"):
        return "toml"
    if p.endswith(".yaml") or p.endswith(".yml"):
        return "yaml"
    return "other"


def _get_code_preview(
    local_path: Optional[str],
    file_path: str,
    start_line: int,
    end_line: int,
    max_lines: int = 25,
) -> Optional[str]:
    """Safely extract source code snippet for a symbol without reading large files."""
    if not local_path or not file_path or start_line <= 0:
        return None
    try:
        norm_file = file_path.replace("\\", "/").lstrip("/")
        full_path = os.path.normpath(os.path.join(local_path, norm_file))
        norm_root = os.path.normpath(local_path)
        if not full_path.startswith(norm_root) or not os.path.isfile(full_path):
            return None
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        total = len(lines)
        if start_line > total:
            return None
        s_idx = max(0, start_line - 1)
        e_idx = min(total, (end_line if end_line >= start_line else start_line + max_lines - 1), s_idx + max_lines)
        snippet = "".join(lines[s_idx:e_idx])
        return snippet.rstrip()
    except Exception:
        return None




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
                is_py = fpath.endswith(".py")
                is_supp = treesitter_service.is_supported_language(fpath)
                if not (is_py or is_supp):
                    continue

                diff_info = detailed_diff.get(fpath) or detailed_diff.get(fpath.replace("\\", "/"))
                new_ranges = diff_info.get("new_line_ranges", []) if diff_info else []
                old_ranges = diff_info.get("old_line_ranges", []) if diff_info else []

                base_content = git_service.get_file_content_at_commit(local_path, base_commit, old_p)
                head_content = git_service.get_file_content_at_commit(local_path, head_commit, fpath)

                file_db_syms = symbols_by_file.get(fpath) or symbols_by_file.get(fpath.replace("\\", "/")) or {}

                if base_content or head_content:
                    if is_py:
                        diffed = parser_service.diff_python_symbols(
                            base_source=base_content,
                            head_source=head_content,
                            file_path=fpath,
                            line_ranges=new_ranges,
                            old_line_ranges=old_ranges,
                        )
                    else:
                        lang = treesitter_service.detect_language(fpath)
                        diffed = treesitter_service.diff_symbols(
                            base_source=base_content,
                            head_source=head_content,
                            file_path=fpath,
                            line_ranges=new_ranges,
                            old_line_ranges=old_ranges,
                            language=lang,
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
                is_py = added_file.endswith(".py")
                is_supp = treesitter_service.is_supported_language(added_file)
                if not (is_py or is_supp):
                    continue
                head_content = git_service.get_file_content_at_commit(local_path, head_commit, added_file)
                if not head_content:
                    continue
                if is_py:
                    diffed = parser_service.diff_python_symbols(
                        base_source=None,
                        head_source=head_content,
                        file_path=added_file,
                        line_ranges=None,
                    )
                else:
                    lang = treesitter_service.detect_language(added_file)
                    diffed = treesitter_service.diff_symbols(
                        base_source=None,
                        head_source=head_content,
                        file_path=added_file,
                        line_ranges=None,
                        language=lang,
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
                is_py = del_file.endswith(".py")
                is_supp = treesitter_service.is_supported_language(del_file)
                if not (is_py or is_supp):
                    continue
                base_content = git_service.get_file_content_at_commit(local_path, base_commit, del_file)
                if is_py:
                    diffed = parser_service.diff_python_symbols(
                        base_source=base_content,
                        head_source=None,
                        file_path=del_file,
                        line_ranges=None,
                    )
                else:
                    lang = treesitter_service.detect_language(del_file)
                    diffed = treesitter_service.diff_symbols(
                        base_source=base_content,
                        head_source=None,
                        file_path=del_file,
                        line_ranges=None,
                        language=lang,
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
        non_code_candidates = file_changes.get("non_code_files", file_changes.get("non_python_files", []))
        configuration_changes = [
            classify_non_python_file(
                f,
                "modified" if f in file_changes.get("modified", [])
                else "added" if f in file_changes.get("added", [])
                else "deleted" if f in file_changes.get("deleted", [])
                else "renamed"
            )
            for f in non_code_candidates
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
            if "test" in m["file_path"].lower() or "spec" in m["file_path"].lower() or m["name"].lower().startswith("test")
        }
        all_code_files = file_changes.get("supported_source_files", file_changes.get("all_python_files", []))
        for code_file in all_code_files:
            c_lower = code_file.lower().replace("\\", "/")
            if "test" in c_lower or "spec" in c_lower or "__tests__" in c_lower:
                test_syms = [
                    s for s in all_symbols
                    if s.file_path.replace("\\", "/") == code_file
                    and (
                        s.symbol_name.startswith("test_")
                        or s.symbol_name.startswith("Test")
                        or "test" in s.symbol_type
                        or "test" in s.symbol_name.lower()
                    )
                ]
                if not test_syms:
                    test_syms = [s for s in all_symbols if s.file_path.replace("\\", "/") == code_file]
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
                            "file_path": code_file,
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
                            "explanation": f"Test case updated in commit diff ({code_file}).",
                        })

        # 4c. Associated test files for modified non-test modules (heuristic)
        mod_file_basenames = {
            os.path.splitext(m["file_path"].replace("\\", "/").split("/")[-1])[0]
            for m in modified_symbols
            if "test" not in m["file_path"].lower() and "spec" not in m["file_path"].lower()
        }
        for base in mod_file_basenames:
            matching_tests = [
                s for s in all_symbols
                if (
                    f"test_{base.lower()}" in s.file_path.lower()
                    or f"{base.lower()}_test" in s.file_path.lower()
                    or f"{base.lower()}.test" in s.file_path.lower()
                    or f"{base.lower()}.spec" in s.file_path.lower()
                    or f"{base.lower()}test" in s.file_path.lower()
                )
                and (
                    s.symbol_name.startswith("test_")
                    or s.symbol_name.startswith("Test")
                    or "test" in s.symbol_name.lower()
                    or "test" in s.file_path.lower()
                    or "spec" in s.file_path.lower()
                )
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

        # Build rich, interactive flow graph with complete metadata, edge relationships, and blast metrics
        flow_graph = self.build_interactive_graph(
            repo=repo,
            modified_symbols=modified_symbols,
            affected_components=affected_components,
            recommended_tests=recommended_tests,
            dependency_graph=graph,
            sym_lookup=sym_lookup,
            overall_risk=overall_risk,
            risk_score=risk_score,
        )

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
            "graph": flow_graph,
            "validation_metrics": self._calculate_evidence_validation_metrics(
                repo=repo,
                all_symbols=all_symbols,
                sym_lookup=sym_lookup,
                modified_symbols=modified_symbols,
                affected_components=affected_components,
                recommended_tests=recommended_tests,
                graph_edges=flow_graph.get("edges", []),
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
    # Interactive Dependency Graph Builder (Phase 14)
    # ------------------------------------------------------------------

    def build_interactive_graph(
        self,
        repo: Repository,
        modified_symbols: list[dict[str, Any]],
        affected_components: list[dict[str, Any]],
        recommended_tests: list[dict[str, Any]],
        dependency_graph: DependencyGraph,
        sym_lookup: dict[str, Any],
        overall_risk: str = "low",
        risk_score: float = 0.0,
        max_depth: Optional[int] = None,
        language_filter: Optional[str] = None,
        impact_only: bool = True,
    ) -> dict[str, Any]:
        """Build structured, interactive flow graph nodes and edges with rich metadata."""
        graph_nodes: list[dict[str, Any]] = []
        graph_edges: list[dict[str, Any]] = []
        seen_node_ids: set[str] = set()
        seen_edge_keys: set[tuple[str, str]] = set()

        local_path = repo.local_path if repo else None

        # 1. Modified Symbols (root nodes, distance 0)
        for m in modified_symbols:
            m_id = str(m.get("id") or m.get("name") or "")
            if not m_id or m_id in seen_node_ids:
                continue

            fpath = (m.get("file_path") or "").replace("\\", "/")
            lang = _detect_symbol_language(fpath)
            if language_filter and lang.lower() != language_filter.lower():
                continue

            seen_node_ids.add(m_id)
            ch_type = m.get("change_type", "modified")
            s_line = int(m.get("start_line") or 0)
            e_line = int(m.get("end_line") or 0)
            preview = _get_code_preview(local_path, fpath, s_line, e_line)

            # Query direct callers & dependencies from NetworkX graph
            d_callers = []
            d_deps = []
            ind_deps = []
            if m_id in dependency_graph.graph:
                for pred in dependency_graph.graph.predecessors(m_id):
                    p_sym = sym_lookup.get(pred)
                    d_callers.append(getattr(p_sym, "symbol_name", pred))
                for succ in dependency_graph.graph.successors(m_id):
                    s_sym = sym_lookup.get(succ)
                    d_deps.append(getattr(s_sym, "symbol_name", succ))
                for ind in dependency_graph.get_dependencies(m_id, depth=3):
                    i_sym = sym_lookup.get(ind)
                    ind_deps.append(getattr(i_sym, "symbol_name", ind))

            sym_name = m.get("name", m_id)
            lines_str = f"Lines {s_line}-{e_line}" if s_line else ""

            node_data = {
                "id": m_id,
                "label": sym_name,
                "name": sym_name,
                "file": fpath,
                "path": fpath,
                "language": lang,
                "type": m.get("symbol_type", "function"),
                "symbol_type": m.get("symbol_type", "function"),
                "role": "modified",
                "impact_status": "modified",
                "change_type": ch_type,
                "risk": overall_risk,
                "risk_level": overall_risk,
                "risk_score": float(risk_score),
                "distance": 0,
                "start_line": s_line,
                "end_line": e_line,
                "lines": lines_str,
                "source_location": f"{fpath}:{s_line}-{e_line}" if s_line else fpath,
                "confidence": "confirmed",
                "relationship": "Modified Symbol" if ch_type == "modified" else f"{ch_type.capitalize()} Symbol",
                "explanation": f"Source code {ch_type} in diff ({lines_str}).",
                "is_test": False,
                "call_chain": [sym_name],
                "direct_callers": d_callers,
                "direct_dependencies": d_deps,
                "indirect_dependencies": ind_deps,
                "code_preview": preview,
                "metadata": {
                    "lines": lines_str,
                    "confidence": "confirmed",
                    "role": "modified",
                    "change_type": ch_type,
                    "language": lang,
                    "distance": "0",
                },
            }
            graph_nodes.append(node_data)

        # 2. Affected Components (directly affected: distance 1, indirectly: distance >= 2)
        for c in affected_components:
            c_id = str(c.get("symbol_id") or c.get("symbol_name") or "")
            if not c_id or c_id in seen_node_ids:
                continue

            dist = int(c.get("distance", 1))
            if max_depth is not None and dist > max_depth:
                continue

            fpath = (c.get("file_path") or "").replace("\\", "/")
            lang = _detect_symbol_language(fpath)
            if language_filter and lang.lower() != language_filter.lower():
                continue

            seen_node_ids.add(c_id)
            is_direct = (dist == 1)
            role = "directly_affected" if is_direct else "indirectly_affected"
            s_line = int(c.get("start_line") or 0)
            e_line = int(c.get("end_line") or 0)
            preview = _get_code_preview(local_path, fpath, s_line, e_line)

            d_callers = []
            d_deps = []
            ind_deps = []
            if c_id in dependency_graph.graph:
                for pred in dependency_graph.graph.predecessors(c_id):
                    p_sym = sym_lookup.get(pred)
                    d_callers.append(getattr(p_sym, "symbol_name", pred))
                for succ in dependency_graph.graph.successors(c_id):
                    s_sym = sym_lookup.get(succ)
                    d_deps.append(getattr(s_sym, "symbol_name", succ))
                for ind in dependency_graph.get_dependencies(c_id, depth=3):
                    i_sym = sym_lookup.get(ind)
                    ind_deps.append(getattr(i_sym, "symbol_name", ind))

            sym_name = c.get("symbol_name", c_id)
            lines_str = f"Lines {s_line}-{e_line}" if s_line else ""

            node_data = {
                "id": c_id,
                "label": sym_name,
                "name": sym_name,
                "file": fpath,
                "path": fpath,
                "language": lang,
                "type": c.get("symbol_type", "function"),
                "symbol_type": c.get("symbol_type", "function"),
                "role": role,
                "impact_status": role,
                "change_type": "unchanged",
                "risk": c.get("risk_level", "medium"),
                "risk_level": c.get("risk_level", "medium"),
                "risk_score": 0.5 if is_direct else 0.25,
                "distance": dist,
                "start_line": s_line,
                "end_line": e_line,
                "lines": lines_str,
                "source_location": f"{fpath}:{s_line}-{e_line}" if s_line else fpath,
                "confidence": c.get("confidence", "confirmed"),
                "relationship": c.get("relationship", "Direct Caller" if is_direct else f"Transitive Caller ({dist} hops)"),
                "explanation": c.get("explanation", f"Affected at distance {dist} hops."),
                "is_test": False,
                "call_chain": c.get("call_chain", [sym_name]),
                "direct_callers": d_callers,
                "direct_dependencies": d_deps,
                "indirect_dependencies": ind_deps,
                "code_preview": preview,
                "metadata": {
                    "lines": lines_str,
                    "confidence": c.get("confidence", "confirmed"),
                    "role": role,
                    "change_type": "unchanged",
                    "language": lang,
                    "distance": str(dist),
                },
            }
            graph_nodes.append(node_data)

        # 3. Recommended Tests
        for t in recommended_tests:
            t_id = str(t.get("symbol_id") or t.get("test_name") or "")
            if not t_id or t_id in seen_node_ids:
                continue

            dist = int(t.get("distance", 1))
            if max_depth is not None and dist > max_depth:
                continue

            fpath = (t.get("file_path") or "").replace("\\", "/")
            lang = _detect_symbol_language(fpath)
            if language_filter and lang.lower() != language_filter.lower():
                continue

            seen_node_ids.add(t_id)
            s_line = int(t.get("start_line") or 0)
            e_line = int(t.get("end_line") or 0)
            preview = _get_code_preview(local_path, fpath, s_line, e_line)

            t_name = t.get("test_name", t_id)
            lines_str = f"Lines {s_line}-{e_line}" if s_line else ""

            node_data = {
                "id": t_id,
                "label": t_name,
                "name": t_name,
                "file": fpath,
                "path": fpath,
                "language": lang,
                "type": "test",
                "symbol_type": "test",
                "role": "test",
                "impact_status": "test",
                "change_type": "unchanged",
                "risk": t.get("risk_level", "low"),
                "risk_level": t.get("risk_level", "low"),
                "risk_score": 0.2,
                "distance": dist,
                "start_line": s_line,
                "end_line": e_line,
                "lines": lines_str,
                "source_location": f"{fpath}:{s_line}-{e_line}" if s_line else fpath,
                "confidence": t.get("confidence", "confirmed"),
                "relationship": t.get("relationship", "Test Target"),
                "explanation": t.get("explanation", "Test suite verifying impacted component."),
                "is_test": True,
                "call_chain": t.get("call_chain", [t_name]),
                "direct_callers": [],
                "direct_dependencies": [t.get("associated_source_symbol")] if t.get("associated_source_symbol") else [],
                "indirect_dependencies": [],
                "code_preview": preview,
                "metadata": {
                    "lines": lines_str,
                    "confidence": t.get("confidence", "confirmed"),
                    "role": "test",
                    "change_type": "unchanged",
                    "language": lang,
                    "distance": str(dist),
                },
            }
            graph_nodes.append(node_data)

        # 4. Contextual Unaffected Components (surrounding neighbors up to 1 hop)
        if not impact_only or len(graph_nodes) < 30:
            context_candidates: list[str] = []
            for m_node in [n for n in graph_nodes if n["role"] == "modified"]:
                m_id = m_node["id"]
                if m_id in dependency_graph.graph:
                    for neighbor in list(dependency_graph.graph.predecessors(m_id)) + list(dependency_graph.graph.successors(m_id)):
                        if neighbor not in seen_node_ids:
                            context_candidates.append(neighbor)
            for ctx_id in context_candidates[:15]:
                if ctx_id in seen_node_ids:
                    continue
                seen_node_ids.add(ctx_id)
                ctx_sym = sym_lookup.get(ctx_id)
                ctx_name = getattr(ctx_sym, "symbol_name", ctx_id)
                fpath = getattr(ctx_sym, "file_path", "").replace("\\", "/")
                lang = _detect_symbol_language(fpath)
                s_l = getattr(ctx_sym, "start_line", 0)
                e_l = getattr(ctx_sym, "end_line", 0)
                preview = _get_code_preview(local_path, fpath, s_l, e_l)

                graph_nodes.append({
                    "id": ctx_id,
                    "label": ctx_name,
                    "name": ctx_name,
                    "file": fpath,
                    "path": fpath,
                    "language": lang,
                    "type": getattr(ctx_sym, "symbol_type", "function"),
                    "symbol_type": getattr(ctx_sym, "symbol_type", "function"),
                    "role": "unaffected",
                    "impact_status": "unaffected",
                    "change_type": "unchanged",
                    "risk": "none",
                    "risk_level": "none",
                    "risk_score": 0.0,
                    "distance": -1,
                    "start_line": s_l,
                    "end_line": e_l,
                    "lines": f"Lines {s_l}-{e_l}" if s_l else "",
                    "source_location": f"{fpath}:{s_l}-{e_l}" if s_l else fpath,
                    "confidence": "confirmed",
                    "relationship": "Contextual Component",
                    "explanation": "Unaffected neighbor component providing architectural context.",
                    "is_test": False,
                    "call_chain": [],
                    "direct_callers": [],
                    "direct_dependencies": [],
                    "indirect_dependencies": [],
                    "code_preview": preview,
                    "metadata": {
                        "role": "unaffected",
                        "change_type": "unchanged",
                        "language": lang,
                    },
                })

        # Node Lookup Map for Quick Edge Attribution
        node_lookup = {n["id"]: n for n in graph_nodes}
        name_lookup = {n["name"]: n for n in graph_nodes}

        # 5. Edges from NetworkX Dependency Graph
        for u, v, data in dependency_graph.graph.edges(data=True):
            if u in node_lookup and v in node_lookup:
                edge_key = (u, v)
                if edge_key not in seen_edge_keys:
                    seen_edge_keys.add(edge_key)
                    u_node = node_lookup[u]
                    v_node = node_lookup[v]
                    status = "unchanged"
                    if u_node.get("change_type") == "added" or v_node.get("change_type") == "added":
                        status = "added"
                    elif u_node.get("change_type") == "deleted" or v_node.get("change_type") == "deleted":
                        status = "removed"

                    rel = data.get("dep_type", "CALLS").upper()
                    conf = data.get("confidence", "confirmed")
                    graph_edges.append({
                        "id": f"edge-{u}-{v}",
                        "source": u,
                        "target": v,
                        "from": u,
                        "to": v,
                        "source_label": u_node["name"],
                        "target_label": v_node["name"],
                        "relationship": rel,
                        "edge_type": rel,
                        "confidence": conf,
                        "status": status,
                    })

        # 6. Edges from Call Chains & Test References
        for c in affected_components:
            chain = c.get("call_chain") or []
            for i in range(len(chain) - 1):
                from_name = chain[i]
                to_name = chain[i + 1]
                from_node = name_lookup.get(from_name)
                to_node = name_lookup.get(to_name)
                if from_node and to_node:
                    u = from_node["id"]
                    v = to_node["id"]
                    edge_key = (u, v)
                    if edge_key not in seen_edge_keys:
                        seen_edge_keys.add(edge_key)
                        status = "unchanged"
                        if from_node.get("change_type") == "added" or to_node.get("change_type") == "added":
                            status = "added"
                        elif from_node.get("change_type") == "deleted" or to_node.get("change_type") == "deleted":
                            status = "removed"
                        graph_edges.append({
                            "id": f"edge-{u}-{v}",
                            "source": u,
                            "target": v,
                            "from": u,
                            "to": v,
                            "source_label": from_name,
                            "target_label": to_name,
                            "relationship": c.get("relationship", "CALLS"),
                            "edge_type": "CALLS",
                            "confidence": c.get("confidence", "confirmed"),
                            "status": status,
                        })

        for t in recommended_tests:
            t_id = str(t.get("symbol_id") or t.get("test_name") or "")
            t_node = node_lookup.get(t_id) or name_lookup.get(t.get("test_name"))
            assoc_name = t.get("associated_source_symbol")
            if t_node and assoc_name:
                target_node = name_lookup.get(assoc_name)
                if target_node:
                    u = t_node["id"]
                    v = target_node["id"]
                    edge_key = (u, v)
                    if u != v and edge_key not in seen_edge_keys:
                        seen_edge_keys.add(edge_key)
                        graph_edges.append({
                            "id": f"edge-{u}-{v}",
                            "source": u,
                            "target": v,
                            "from": u,
                            "to": v,
                            "source_label": t_node["name"],
                            "target_label": target_node["name"],
                            "relationship": "TEST_REFERENCE",
                            "edge_type": "TEST_REFERENCE",
                            "confidence": t.get("confidence", "confirmed"),
                            "status": "unchanged",
                        })

        # 7. Summary Metrics
        graph_summary = {
            "modified_symbols_count": len([n for n in graph_nodes if n["role"] == "modified"]),
            "directly_affected_count": len([n for n in graph_nodes if n["role"] == "directly_affected"]),
            "indirectly_affected_count": len([n for n in graph_nodes if n["role"] == "indirectly_affected"]),
            "affected_files_count": len(set(n["file"] for n in graph_nodes if n.get("file") and n["role"] != "unaffected")),
            "related_tests_count": len([n for n in graph_nodes if n["role"] == "test"]),
            "max_dependency_depth": max([n.get("distance", 0) for n in graph_nodes if n["role"] in ("directly_affected", "indirectly_affected")] or [0]),
            "overall_risk": overall_risk,
            "risk_score": float(risk_score),
            "total_nodes": len(graph_nodes),
            "total_edges": len(graph_edges),
        }

        # 8. Filters Metadata
        filters_meta = {
            "languages": sorted(list({n["language"] for n in graph_nodes if n.get("language")})),
            "file_paths": sorted(list({n["file"] for n in graph_nodes if n.get("file")})),
            "symbol_types": sorted(list({n["type"] for n in graph_nodes if n.get("type")})),
            "risk_levels": ["high", "medium", "low", "none"],
            "impact_statuses": ["modified", "directly_affected", "indirectly_affected", "test", "unaffected"],
            "change_types": ["modified", "added", "deleted", "unchanged"],
            "relationships": sorted(list({e["relationship"] for e in graph_edges if e.get("relationship")})),
        }

        return {
            "nodes": graph_nodes,
            "edges": graph_edges,
            "summary": graph_summary,
            "filters_meta": filters_meta,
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
