"""Tests for benchmark runner harness."""

import pytest
from app.evaluation.benchmark import BenchmarkRunner, get_standard_scenarios


def test_standard_scenarios_structure():
    scenarios = get_standard_scenarios()
    assert len(scenarios) >= 2
    for sc in scenarios:
        assert sc.name
        assert sc.modified_symbol
        assert len(sc.symbols) > 0
        assert len(sc.ground_truth_impacted) > 0


def test_benchmark_runner_executes_all_models():
    runner = BenchmarkRunner()
    scenarios = get_standard_scenarios()[:1]  # Run against 1 scenario for fast testing
    results = runner.run_benchmark(scenarios)

    assert len(results) == 3
    names = [r.model_name for r in results]
    assert any("Static" in n for n in names)
    assert any("Semantic" in n for n in names)
    assert any("Hybrid" in n for n in names)

    for r in results:
        assert 0.0 <= r.precision_at_3 <= 1.0
        assert 0.0 <= r.recall_at_3 <= 1.0
        assert r.evidence_validity == 1.0
        assert r.unsupported_claim_rate == 0.0
        assert r.avg_latency_ms >= 0.0
