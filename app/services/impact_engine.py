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
    confirmed_tests: list[Any] | None = None,
) -> dict[str, Any]:
    """Calculate an explainable, deterministic multi-factor risk assessment.

    Formula:
        TotalScore = clamp(0, 100, S_mod + S_aff + S_depth + S_api + S_crit - S_cov + S_cfg)

    Factors:
    - S_mod (Modified Symbols): 5 points per modified symbol (max 20)
    - S_aff (Blast Radius): 0 (0 affected), 15 (1-3), 25 (4-7), 40 (8+ affected components)
    - S_depth (Dependency Depth): 0 (0 hops), 5 (1 hop), 15 (2 hops), 30 (3+ hops)
    - S_api (Public API & Breaking Changes): 50 (deleted public), 35 (signature changed), 15 (public modified)
    - S_crit (Critical Modules): 20 if core/api/auth/models/payment/db/security touched, else 0
    - S_cov (Confirmed Test Discount): -10 if confirmed tests exercise the changes, else 0
    - S_cfg (Configuration & Non-Python): +25 (manifest), +15 (ci_cd), +15 (app_config)

    Thresholds:
    - High Risk: TotalScore >= 35 OR deleted public API
    - Medium Risk: 15 <= TotalScore < 35 OR any affected components / modified symbols
    - Low Risk: TotalScore < 15
    """
    risk_factors: list[str] = []

    # 1. Modified Symbols Baseline (S_mod)
    num_mod = len(modified_symbols)
    s_mod = min(20, num_mod * 5)
    if num_mod > 0:
        risk_factors.append(f"Symbol Modifications ({s_mod} pts): {num_mod} code symbol(s) modified.")

    # 2. Breaking Changes and Public Interface Impact (S_api)
    deleted_public = [
        s for s in modified_symbols
        if s.get("change_type") == "deleted" and s.get("is_public", True)
    ]
    sig_changed = [
        s for s in modified_symbols
        if s.get("signature_changed") and s.get("is_public", True)
    ]
    public_modified = [
        s for s in modified_symbols
        if s.get("change_type") == "modified" and s.get("is_public", True) and not s.get("signature_changed")
    ]

    # 3. Blast Radius - Number of Affected Components (S_aff)
    num_affected = len(affected_components)

    s_api = 0
    if deleted_public:
        s_api = 50
        names = ", ".join(f"'{s['name']}'" for s in deleted_public[:3])
        risk_factors.append(
            f"Breaking Change (50 pts): Public symbol(s) {names} deleted; existing external or internal callers will fail."
        )
    elif sig_changed:
        s_api = 35
        names = ", ".join(f"'{s['name']}'" for s in sig_changed[:3])
        risk_factors.append(
            f"Public Interface Altered (35 pts): Parameter signature changed for {names}; may break existing caller contracts."
        )
    elif public_modified:
        names = ", ".join(f"'{s['name']}'" for s in public_modified[:3])
        if num_affected > 0:
            s_api = 15
            risk_factors.append(
                f"Public Symbol Modified (15 pts): Implementation changed in public function/method(s) {names} with {num_affected} downstream caller(s)."
            )
        else:
            s_api = 5
            risk_factors.append(
                f"Isolated Public Symbol Modified (5 pts): Implementation changed in {names} with no detected internal callers (low potential external uncertainty)."
            )

    if num_affected >= 8:
        s_aff = 40
        risk_factors.append(
            f"Large Blast Radius (40 pts): {num_affected} downstream components impacted across the repository."
        )
    elif num_affected >= 4:
        s_aff = 25
        risk_factors.append(
            f"Moderate Blast Radius (25 pts): {num_affected} downstream components affected."
        )
    elif num_affected >= 1:
        s_aff = 15
        risk_factors.append(
            f"Localized Blast Radius (15 pts): {num_affected} downstream component(s) affected."
        )
    else:
        s_aff = 0

    # 4. Dependency Depth (S_depth)
    max_depth = 0
    for c in affected_components:
        dist = getattr(c, "distance", None) or (c.get("distance") if isinstance(c, dict) else 0) or 0
        if dist > max_depth:
            max_depth = dist

    if max_depth >= 3:
        s_depth = 30
        risk_factors.append(
            f"Deep Transitive Ripple Effect (30 pts): Changes propagate across {max_depth} architectural dependency hops."
        )
    elif max_depth == 2:
        s_depth = 15
        risk_factors.append("Transitive Impact (15 pts): Changes ripple to indirect callers (2 hops).")
    elif max_depth == 1:
        s_depth = 5
        risk_factors.append("Direct Dependency (5 pts): Affected components are immediate callers (1 hop).")
    else:
        s_depth = 0

    # 5. Critical Modules (S_crit)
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
    has_actual_or_contract_impact = (
        num_affected > 0
        or bool(deleted_public)
        or bool(sig_changed)
        or bool(configuration_changes)
    )
    if crit_hits and has_actual_or_contract_impact:
        s_crit = 20
        sample_crits = ", ".join(crit_hits[:2])
        risk_factors.append(f"Critical Path Involved (20 pts): Architectural core module(s) impacted ({sample_crits}).")
    else:
        s_crit = 0

    # 6. Configuration & Non-Python Changes (S_cfg)
    s_cfg = 0
    if configuration_changes:
        dep_configs = [c for c in configuration_changes if c.get("category") == "dependency_manifest"]
        ci_configs = [c for c in configuration_changes if c.get("category") == "ci_cd"]
        app_configs = [c for c in configuration_changes if c.get("category") == "app_config"]

        if dep_configs:
            s_cfg += 25
            files = ", ".join(c["file_path"] for c in dep_configs[:2])
            risk_factors.append(f"Package Manifest Altered (25 pts): External dependencies or build pins modified ({files}).")
        if ci_configs:
            s_cfg += 15
            files = ", ".join(c["file_path"] for c in ci_configs[:2])
            risk_factors.append(f"CI/CD Pipeline Modified (15 pts): Automated build and test runner altered ({files}).")
        if app_configs:
            s_cfg += 15
            files = ", ".join(c["file_path"] for c in app_configs[:2])
            risk_factors.append(f"Application Configuration Modified (15 pts): Runtime behavior may change ({files}).")

    # 7. Test Coverage Discount (S_cov)
    tests_list = confirmed_tests or []
    if tests_list and (num_affected > 0 or num_mod > 0):
        s_cov = 10
        risk_factors.append(f"Verified Test Coverage (-10 pts): {len(tests_list)} confirmed test suite(s) exercise affected code paths.")
    else:
        s_cov = 0

    # Calculate Total Score
    total_raw = s_mod + s_aff + s_depth + s_api + s_crit + s_cfg - s_cov
    total_score = max(0, min(100, total_raw))

    # Determine Classification
    if total_score >= 35 or bool(deleted_public):
        overall_risk = "high"
    elif total_score >= 15 or bool(affected_components):
        overall_risk = "medium"
    else:
        overall_risk = "low"

    if not risk_factors:
        if not modified_symbols and not configuration_changes:
            risk_factors.append("Clean diff: No code symbol modifications or configuration changes.")
        else:
            risk_factors.append("Low risk: Changes are isolated with zero downstream callers.")

    # Synthesize explainable summary
    if not modified_symbols:
        if configuration_changes:
            cats = ", ".join(set(c.get("category_label", "Config") for c in configuration_changes))
            summary_explanation = (
                f"No code symbol modifications detected. Identified {len(configuration_changes)} "
                f"configuration change(s) ({cats}). Overall risk classified as {overall_risk.upper()} (score: {total_score}/100)."
            )
        else:
            summary_explanation = "No code symbol modifications detected between the specified commits."
    else:
        mod_names = ", ".join(f"'{m['name']}'" for m in modified_symbols[:4])
        if len(modified_symbols) > 4:
            mod_names += f" and {len(modified_symbols) - 4} more"
        summary_explanation = (
            f"Modifications in {mod_names} result in {num_affected} affected downstream component(s) "
            f"across {max_depth or 1} dependency hop(s). Risk classified as {overall_risk.upper()} (score: {total_score}/100)."
        )

    return {
        "overall_risk": overall_risk,
        "risk_score": min(1.0, round(total_score / 100.0, 2)),
        "risk_factors": risk_factors,
        "summary_explanation": summary_explanation,
        "score_breakdown": {
            "modified_symbols": s_mod,
            "affected_components": s_aff,
            "dependency_depth": s_depth,
            "public_api": s_api,
            "critical_modules": s_crit,
            "configuration": s_cfg,
            "test_coverage_discount": -s_cov,
            "total_score": total_score,
        },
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

        all_mod_ids = set()
        for mod_sym in modified_symbols:
            if isinstance(mod_sym, dict):
                mid = str(mod_sym.get("id") or mod_sym.get("name") or "")
            else:
                mid = getattr(mod_sym, "id", str(getattr(mod_sym, "name", "")))
            if mid:
                all_mod_ids.add(mid)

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
                    if caller_id in all_mod_ids:
                        continue  # Never include any modified symbol as a downstream affected dependent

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

            # Determine confidence from the edge in the graph
            is_inferred = False
            for i in range(len(id_path) - 1):
                c_id = id_path[i + 1]
                t_id = id_path[i]
                edge_data = dependency_graph.graph.get_edge_data(c_id, t_id, {})
                if edge_data.get("confidence") == "inferred":
                    is_inferred = True
                    break
            conf = "heuristic" if is_inferred else "confirmed"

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
                confidence=conf,
                relationship=rel,
                start_line=start_l,
                end_line=end_l,
                evidence={
                    "hop_distance": distance,
                    "call_chain": named_path,
                    "source_modified_symbol": named_path[0] if named_path else "",
                    "confidence": conf,
                },
            )

            if is_test:
                tests.append(finding)
            else:
                findings.append(finding)

        # Deduplicate tests by (symbol_name, file_path)
        seen_test_keys: set[tuple[str, str]] = set()
        deduped_tests: list[ImpactFindingResult] = []
        for t in tests:
            t_key = (t.symbol_name, t.file_path)
            if t_key not in seen_test_keys:
                seen_test_keys.add(t_key)
                deduped_tests.append(t)
        tests = deduped_tests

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
