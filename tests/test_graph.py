import pytest
from app.services.graph_service import DependencyGraph


def test_add_symbols():
    g = DependencyGraph()
    g.add_symbol("a", {"name": "func_a"})
    g.add_symbol("b", {"name": "func_b"})
    assert g.graph.number_of_nodes() == 2


def test_add_dependency():
    g = DependencyGraph()
    g.add_symbol("a", {})
    g.add_symbol("b", {})
    g.add_dependency("b", "a", "calls")
    assert g.graph.number_of_edges() == 1


def test_get_dependents():
    g = DependencyGraph()
    g.add_symbol("a", {})
    g.add_symbol("b", {})
    g.add_dependency("b", "a", "calls")  # b calls a, so b depends on a
    dependents = g.get_dependents("a")
    assert "b" in dependents


def test_get_dependents_depth():
    g = DependencyGraph()
    for sym in ["a", "b", "c", "d"]:
        g.add_symbol(sym, {})
    g.add_dependency("b", "a", "calls")
    g.add_dependency("c", "b", "calls")
    g.add_dependency("d", "c", "calls")
    # With depth 2, from 'a' we should find b and c but not d
    dependents_2 = g.get_dependents("a", depth=2)
    assert "b" in dependents_2
    assert "c" in dependents_2
    assert "d" not in dependents_2


def test_get_affected_symbols():
    g = DependencyGraph()
    for sym in ["a", "b", "c"]:
        g.add_symbol(sym, {})
    g.add_dependency("b", "a", "calls")
    g.add_dependency("c", "b", "calls")
    affected = g.get_affected_symbols(["a"])
    assert "b" in affected
    assert "c" in affected


def test_to_dict():
    g = DependencyGraph()
    g.add_symbol("a", {"name": "func_a"})
    g.add_symbol("b", {"name": "func_b"})
    g.add_dependency("b", "a", "calls")
    d = g.to_dict()
    assert "nodes" in d
    assert "edges" in d
    assert len(d["nodes"]) == 2
    assert len(d["edges"]) == 1
