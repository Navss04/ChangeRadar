"""Dependency graph builder using NetworkX directed graphs."""

import logging
from collections import deque
from typing import Any

import networkx as nx

logger = logging.getLogger(__name__)


class DependencyGraph:
    """Directed dependency graph over code symbols.

    Edges are directed *from caller to callee*:  ``caller → callee`` means
    "caller depends on callee".  To find *dependents* of a node (i.e. who
    calls it) we traverse the graph in reverse.
    """

    def __init__(self) -> None:
        self.graph: nx.DiGraph = nx.DiGraph()

    # ------------------------------------------------------------------
    # Building the graph
    # ------------------------------------------------------------------

    def add_symbol(self, symbol_id: str, metadata: dict[str, Any]) -> None:
        """Add a symbol node with the given metadata."""
        self.graph.add_node(symbol_id, **metadata)

    def add_dependency(
        self, caller_id: str, callee_id: str, dep_type: str, confidence: str = "confirmed"
    ) -> None:
        """Add a directed edge caller → callee with the given dependency type and confidence."""
        self.graph.add_edge(caller_id, callee_id, dep_type=dep_type, confidence=confidence)

    # ------------------------------------------------------------------
    # Querying
    # ------------------------------------------------------------------

    def get_dependents(self, symbol_id: str, depth: int = 3) -> list[str]:
        """Return all nodes that depend on *symbol_id* up to *depth* hops.

        A node X is a dependent of Y if there is a directed path X → Y in the
        graph (i.e. X calls Y directly or transitively).  We find these by
        doing a BFS on the *reversed* graph starting from symbol_id.
        Excludes self-loops.
        """
        if symbol_id not in self.graph:
            return []

        reversed_graph = self.graph.reverse(copy=False)
        deps = self._bfs(reversed_graph, symbol_id, depth)
        return [d for d in deps if d != symbol_id]

    def get_dependencies(self, symbol_id: str, depth: int = 3) -> list[str]:
        """Return all nodes that *symbol_id* depends on up to *depth* hops."""
        if symbol_id not in self.graph:
            return []

        deps = self._bfs(self.graph, symbol_id, depth)
        return [d for d in deps if d != symbol_id]

    # ------------------------------------------------------------------
    # Impact analysis
    # ------------------------------------------------------------------

    def get_affected_symbols(
        self, changed_symbol_ids: list[str], depth: int = 3
    ) -> list[str]:
        """Return the deduplicated union of dependents for all changed symbols (excluding changed symbols)."""
        seen: set[str] = set(changed_symbol_ids)
        result: list[str] = []
        for sym_id in changed_symbol_ids:
            for dep in self.get_dependents(sym_id, depth=depth):
                if dep not in seen:
                    seen.add(dep)
                    result.append(dep)
        return result

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Serialize the graph to a JSON-serializable dict."""
        nodes = [
            {"id": node_id, **data}
            for node_id, data in self.graph.nodes(data=True)
        ]
        edges = [
            {"source": u, "target": v, **data}
            for u, v, data in self.graph.edges(data=True)
        ]
        return {"nodes": nodes, "edges": edges}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _bfs(graph: nx.DiGraph, start: str, depth: int) -> list[str]:
        """BFS from *start* up to *depth* hops; returns visited nodes (excl. start)."""
        visited: set[str] = {start}
        result: list[str] = []
        queue: deque[tuple[str, int]] = deque([(start, 0)])

        while queue:
            current, current_depth = queue.popleft()
            if current_depth >= depth:
                continue
            for neighbor in graph.successors(current):
                if neighbor not in visited:
                    visited.add(neighbor)
                    result.append(neighbor)
                    queue.append((neighbor, current_depth + 1))

        return result
