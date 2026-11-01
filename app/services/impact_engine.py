"""Impact analysis engine: computes blast-radius, risk scoring, and test recommendations."""

import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from app.services.graph_service import DependencyGraph

logger = logging.getLogger(__name__)


@dataclass
class ImpactFindingResult:
    symbol_id: str
    symbol_name: str
    file_path: str
    symbol_type: str
    is_test: bool
    risk_level: str  # 'high', 'medium', 'low'
    distance: int  # shortest hop distance from a modified symbol
    path: list[str]  # chain of symbol names from modified -> affected
    explanation: str
    confidence: str = "confirmed"  # 'confirmed' | 'heuristic'
    relationship: str = ""  # 'Direct Caller', 'Transitive Caller (2 hops)', 'Confirmed Test Call'
    start_line: int = 0
    end_line: int = 0
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class ImpactAnalysisReport:
    modified_symbols: list[dict[str, Any]]
    affected_components: list[ImpactFindingResult]
    recommended_tests: list[ImpactFindingResult]
    summary_explanation: str
    overall_risk: str = "low"
    risk_score: float = 0.0
    risk_factors: list[str] = field(default_factory=list)


def assess_change_risk(
    modified_symbols: list[dict[str, Any]],
    affected_components: list[Any],
    configuration_changes: list[dict[str, Any]],
    file_changes: dict[str, Any],
) -> dict[str, Any]:
    """Calculate an explainable, multi-factor risk assessment.

    Evaluates:
    - Number of affected callers and downstream blast radius
    - Maximum dependency traversal depth
    - Public function modifications, signature changes, and deletions (breaking changes)
    - Critical architectural module involvement (api, core, models, auth, etc.)
    - Configuration and CI/CD workflow alterations
    """
    risk_score = 0
    risk_factors: list[str] = []

    # 1. Breaking Changes and Public Interface Impact
    deleted_public = [
        s for s in modified_symbols
        if s.get("change_type") == "deleted" and s.get("is_public", True)
    ]
    if deleted_public:
        names = ", ".join(f"'{s['name']}'" for s in deleted_public[:3])
        risk_score += 50
        risk_factors.append(
            f"Breaking Change: Public symbol(s) {names} deleted; existing external or internal callers will fail."
        )

    sig_changed = [
        s for s in modified_symbols
        if s.get("signature_changed") and s.get("is_public", True)
    ]
    if sig_changed:
        names = ", ".join(f"'{s['name']}'" for s in sig_changed[:3])
        risk_score += 35
        risk_factors.append(
            f"Public Interface Altered: Parameter signature changed for {names}; may break existing caller contracts."
        )

    public_modified = [
        s for s in modified_symbols
        if s.get("change_type") == "modified" and s.get("is_public", True) and not s.get("signature_changed")
    ]
    if public_modified:
        names = ", ".join(f"'{s['name']}'" for s in public_modified[:3])
        risk_score += 15
        risk_factors.append(
            f"Public Symbol Modified: Implementation changed in public function/method(s) {names}."
        )

    # 2. Blast Radius (Number of Affected Components)
    num_affected = len(affected_components)
    if num_affected >= 8:
        risk_score += 40
        risk_factors.append(
            f"Large Blast Radius: {num_affected} downstream components impacted across the repository."
        )
    elif num_affected >= 4:
        risk_score += 25
        risk_factors.append(
            f"Moderate Blast Radius: {num_affected} downstream components affected."
        )
    elif num_affected >= 1:
        risk_score += 15
        risk_factors.append(
            f"Localized Blast Radius: {num_affected} downstream component(s) affected."
        )

    # 3. Dependency Depth
    max_depth = 0
    for c in affected_components:
        dist = getattr(c, "distance", None) or (c.get("distance") if isinstance(c, dict) else 0) or 0
        if dist > max_depth:
            max_depth = dist

    if max_depth >= 3:
        risk_score += 30
        risk_factors.append(
            f"Deep Transitive Ripple Effect: Changes propagate across {max_depth} architectural dependency hops."
        )
    elif max_depth == 2:
        risk_score += 15
        risk_factors.append("Transitive Impact: Changes ripple to indirect callers (2 hops).")
    elif max_depth == 1:
        risk_score += 5
        risk_factors.append("Direct Dependency: Affected components are immediate callers (1 hop).")

    # 4. Critical Modules
    critical_keywords = ("api", "auth", "payment", "billing", "core", "models", "db", "config", "security")
    all_affected_files = set()
    for s in modified_symbols:
        f = s.get("file_path", "").lower()
        if f:
            all_affected_files.add(f)
    for c in affected_components:
        f = (getattr(c, "file_path", "") or (c.get("file_path") if isinstance(c, dict) else "")).lower()
        if f:
            all_affected_files.add(f)

    crit_hits = [f for f in all_affected_files if any(kw in f for kw in critical_keywords)]
    if crit_hits:
        risk_score += 20
        sample_crits = ", ".join(crit_hits[:2])
        risk_factors.append(f"Critical Path Involved: Architectural core module(s) impacted ({sample_crits}).")

    # 5. Configuration & Non-Python Changes
    if configuration_changes:
        dep_configs = [c for c in configuration_changes if c.get("category") == "dependency_manifest"]
        ci_configs = [c for c in configuration_changes if c.get("category") == "ci_cd"]
        app_configs = [c for c in configuration_changes if c.get("category") == "app_config"]

        if dep_configs:
            risk_score += 25
            files = ", ".join(c["file_path"] for c in dep_configs[:2])
            risk_factors.append(f"Package Manifest Altered ({files}); external dependencies or build pins modified.")
        if ci_configs:
            risk_score += 15
            files = ", ".join(c["file_path"] for c in ci_configs[:2])
            risk_factors.append(f"CI/CD Pipeline Modified ({files}); automated build and test runner altered.")
        if app_configs:
            risk_score += 15
            files = ", ".join(c["file_path"] for c in app_configs[:2])
            risk_factors.append(f"Application Configuration Modified ({files}); runtime behavior may change.")

    # Classification
    has_high_component = any(
        (getattr(c, "risk_level", None) or (c.get("risk_level") if isinstance(c, dict) else "")) == "high"
        for c in affected_components
    )
    if risk_score >= 35 or bool(deleted_public) or has_high_component:
        overall_risk = "high"
    elif risk_score >= 15 or affected_components or modified_symbols:
        overall_risk = "medium"
    else:
        overall_risk = "low"

    if not risk_factors:
        if not modified_symbols and not configuration_changes:
            risk_factors.append("Clean diff: No Python symbol modifications or configuration changes.")
        else:
            risk_factors.append("Low risk: Changes are isolated with zero downstream callers.")

    # Synthesize explainable summary
    if not modified_symbols:
        if configuration_changes:
            cats = ", ".join(set(c.get("category_label", "Config") for c in configuration_changes))
            summary_explanation = (
                f"No Python code symbol modifications detected. Identified {len(configuration_changes)} "
                f"configuration change(s) ({cats}). Overall risk classified as {overall_risk.upper()}."
            )
        else:
            summary_explanation = "No Python code symbol modifications detected between the specified commits."
    else:
        mod_names = ", ".join(f"'{m['name']}'" for m in modified_symbols[:4])
        if len(modified_symbols) > 4:
            mod_names += f" and {len(modified_symbols) - 4} more"
        summary_explanation = (
            f"Modifications in {mod_names} result in {num_affected} affected downstream component(s) "
            f"across {max_depth or 1} dependency hop(s). Risk classified as {overall_risk.upper()}."
        )

    return {
        "overall_risk": overall_risk,
        "risk_score": min(1.0, round(risk_score / 100.0, 2)),
        "risk_factors": risk_factors,
        "summary_explanation": summary_explanation,
    }



class ImpactEngine:
    """Calculates deterministic impact analysis and blast-radius for code changes."""

    def __init__(self, max_depth: int = 3):
        self.max_depth = max_depth

    @staticmethod
    def is_test_symbol(file_path: str, symbol_name: str) -> bool:
        """Heuristic to check if a symbol or file is a test component."""
        f_lower = file_path.lower().replace("\\", "/")
        s_lower = symbol_name.lower()
        return (
            "/test" in f_lower
            or f_lower.startswith("test")
            or "tests/" in f_lower
            or s_lower.startswith("test_")
            or s_lower.endswith("_test")
            or s_lower.endswith("testcase")
        )

    def analyze(
        self,
        dependency_graph: DependencyGraph,
        modified_symbols: list[Any],
        symbol_lookup: dict[str, Any],
    ) -> ImpactAnalysisReport:
        """Trace downstream impact across the dependency graph.

        Args:
            dependency_graph: DependencyGraph containing caller -> callee edges.
            modified_symbols: List of CodeSymbol or ParsedSymbol that were modified.
            symbol_lookup: Dict mapping symbol_id -> symbol object or dict with metadata.
        """
        # Reversed graph: callee -> callers (following downstream blast-radius)
        rev_graph = dependency_graph.graph.reverse(copy=False)

        # Map affected_id -> (shortest_distance, shortest_path_of_ids)
        affected_info: dict[str, tuple[int, list[str]]] = {}

        for mod_sym in modified_symbols:
            if isinstance(mod_sym, dict):
                mod_id = str(mod_sym.get("id") or mod_sym.get("name") or "")
            else:
                mod_id = getattr(mod_sym, "id", str(getattr(mod_sym, "name", "")))
            if mod_id not in dependency_graph.graph:
                continue

            # BFS with path tracking
            queue: deque[tuple[str, int, list[str]]] = deque([(mod_id, 0, [mod_id])])
            visited_for_mod = {mod_id}

            while queue:
                current_id, depth, path = queue.popleft()
                if depth >= self.max_depth:
                    continue

                for caller_id in rev_graph.successors(current_id):
                    next_depth = depth + 1
                    next_path = path + [caller_id]

                    if caller_id not in affected_info or next_depth < affected_info[caller_id][0]:
                        affected_info[caller_id] = (next_depth, next_path)

                    if caller_id not in visited_for_mod:
                        visited_for_mod.add(caller_id)
                        queue.append((caller_id, next_depth, next_path))

        # Build detailed findings
        findings: list[ImpactFindingResult] = []
        tests: list[ImpactFindingResult] = []

        for affected_id, (distance, id_path) in affected_info.items():
            sym_obj = symbol_lookup.get(affected_id)
            if sym_obj is None:
                continue

            sym_name = getattr(sym_obj, "symbol_name", getattr(sym_obj, "name", affected_id))
            file_path = getattr(sym_obj, "file_path", "")
            sym_type = getattr(sym_obj, "symbol_type", "function")

            # Resolve readable names for path
            named_path = []
            for node_id in id_path:
                node_sym = symbol_lookup.get(node_id)
                n = getattr(node_sym, "symbol_name", getattr(node_sym, "name", node_id))
                named_path.append(n)

            # Assign risk level based on distance
            if distance == 1:
                risk_level = "high"
                origin_name = named_path[0]
                explanation = f"Directly calls or depends on modified symbol '{origin_name}'."
            elif distance == 2:
                risk_level = "medium"
                explanation = f"Indirectly affected (2 hops): {' -> '.join(named_path)}."
            else:
                risk_level = "low"
                explanation = f"Transitively affected ({distance} hops): {' -> '.join(named_path)}."

            is_test = self.is_test_symbol(file_path, sym_name)
            start_l = getattr(sym_obj, "start_line", 0)
            end_l = getattr(sym_obj, "end_line", 0)

            if is_test:
                rel = "Confirmed Test Call" if distance == 1 else f"Confirmed Transitive Test Call ({distance} hops)"
            else:
                rel = "Direct Caller" if distance == 1 else f"Transitive Caller ({distance} hops)"

            finding = ImpactFindingResult(
                symbol_id=affected_id,
                symbol_name=sym_name,
                file_path=file_path,
                symbol_type=sym_type,
                is_test=is_test,
                risk_level=risk_level,
                distance=distance,
                path=named_path,
                explanation=explanation,
                confidence="confirmed",
                relationship=rel,
                start_line=start_l,
                end_line=end_l,
                evidence={
                    "hop_distance": distance,
                    "call_chain": named_path,
                    "source_modified_symbol": named_path[0] if named_path else "",
                    "confidence": "confirmed",
                },
            )

            if is_test:
                tests.append(finding)
            else:
                findings.append(finding)

        # Sort findings: high risk first, then by distance
        risk_order = {"high": 0, "medium": 1, "low": 2}
        findings.sort(key=lambda f: (risk_order.get(f.risk_level, 99), f.distance))
        tests.sort(key=lambda f: (risk_order.get(f.risk_level, 99), f.distance))

        mod_summary = [
            {
                "name": getattr(m, "symbol_name", getattr(m, "name", "")),
                "file": getattr(m, "file_path", ""),
                "type": getattr(m, "symbol_type", ""),
            }
            for m in modified_symbols
        ]

        if not mod_summary:
            summary = "No modified code symbols detected in the provided changes."
        else:
            mod_names = ", ".join(m["name"] for m in mod_summary if m["name"])
            summary = (
                f"Changes in [{mod_names}] impact {len(findings)} component(s) "
                f"and {len(tests)} test suite(s) across up to {self.max_depth} dependency hops."
            )

        return ImpactAnalysisReport(
            modified_symbols=mod_summary,
            affected_components=findings,
            recommended_tests=tests,
            summary_explanation=summary,
        )
