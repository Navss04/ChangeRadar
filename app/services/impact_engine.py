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
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class ImpactAnalysisReport:
    modified_symbols: list[dict[str, Any]]
    affected_components: list[ImpactFindingResult]
    recommended_tests: list[ImpactFindingResult]
    summary_explanation: str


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
                evidence={
                    "hop_distance": distance,
                    "call_chain": named_path,
                    "source_modified_symbol": named_path[0] if named_path else "",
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
