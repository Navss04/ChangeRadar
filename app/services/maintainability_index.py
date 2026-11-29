"""Transparent, language-aware maintainability index calculation engine."""

import math
from typing import Any, Dict, List


def calculate_maintainability_metrics(
    total_files: int,
    total_loc: int,
    symbols_count: int,
    complexity_list: List[Dict[str, Any]],
    module_coupling: Dict[str, Dict[str, Any]],
    circular_dependencies: List[Dict[str, Any]],
    duplication_summary: Dict[str, Any],
    smells_list: List[Dict[str, Any]],
    primary_language: str = "python",
) -> Dict[str, Any]:
    """Calculate an explainable, language-aware maintainability index and health breakdown."""

    # 1. Architecture Component (0 - 100)
    # Penalized by circular dependencies and highly coupled hub modules
    arch_base = 100.0
    num_cycles = len(circular_dependencies)
    cycle_penalty = min(40.0, num_cycles * 15.0)

    num_modules = max(1, len(module_coupling))
    high_coupling_modules = sum(
        1 for c in module_coupling.values()
        if (c.get("afferent_coupling", 0) + c.get("efferent_coupling", 0)) > 10
    )
    coupling_penalty = min(30.0, (high_coupling_modules / num_modules) * 50.0)

    architecture_score = max(0.0, round(arch_base - cycle_penalty - coupling_penalty, 2))

    # 2. Complexity Component (0 - 100)
    # Language-aware evaluation of cyclomatic complexity and nesting
    complexities = [c.get("cyclomatic_complexity", 1) for c in complexity_list if c.get("cyclomatic_complexity")]
    avg_complexity = (sum(complexities) / len(complexities)) if complexities else 1.0
    max_complexity = max(complexities) if complexities else 1.0

    nestings = [c.get("max_nesting_depth", 0) for c in complexity_list if c.get("max_nesting_depth")]
    avg_nesting = (sum(nestings) / len(nestings)) if nestings else 0.0

    # Language tolerance adjustments:
    # Go uses verbose if err != nil error checks, so we use a higher complexity tolerance
    cyclo_threshold = 4.0 if primary_language == "go" else 3.0
    complexity_penalty = min(40.0, max(0.0, (avg_complexity - cyclo_threshold) * 8.0))
    nesting_penalty = min(20.0, max(0.0, (avg_nesting - 2.0) * 10.0))

    complexity_score = max(0.0, round(100.0 - complexity_penalty - nesting_penalty, 2))

    # 3. Cleanliness Component (0 - 100)
    # Evaluated from code duplication percentage and density of severe code smells
    dup_pct = duplication_summary.get("duplication_percentage", 0.0)
    dup_penalty = min(40.0, dup_pct * 2.0)  # 20% duplicate lines = 40pt penalty

    high_smells = sum(1 for s in smells_list if s.get("severity") == "high")
    med_smells = sum(1 for s in smells_list if s.get("severity") == "medium")
    smell_penalty = min(40.0, (high_smells * 5.0) + (med_smells * 2.0))

    cleanliness_score = max(0.0, round(100.0 - dup_penalty - smell_penalty, 2))

    # Overall Maintainability Index (Weighted combination)
    overall_mi = round((0.35 * architecture_score) + (0.35 * complexity_score) + (0.30 * cleanliness_score), 1)

    if overall_mi >= 85.0:
        rating = "A"
        health_status = "Excellent"
    elif overall_mi >= 70.0:
        rating = "B"
        health_status = "Good"
    elif overall_mi >= 55.0:
        rating = "C"
        health_status = "Fair"
    else:
        rating = "D"
        health_status = "Needs Improvement"

    # Complexity distribution buckets
    complexity_distribution = {
        "low (1-5)": sum(1 for c in complexities if c <= 5),
        "moderate (6-10)": sum(1 for c in complexities if 6 <= c <= 10),
        "high (11-20)": sum(1 for c in complexities if 11 <= c <= 20),
        "very_high (>20)": sum(1 for c in complexities if c > 20),
    }

    return {
        "maintainability_index": overall_mi,
        "maintainability_rating": rating,
        "health_status": health_status,
        "primary_language": primary_language,
        "score_breakdown": {
            "architecture_score": architecture_score,
            "complexity_score": complexity_score,
            "cleanliness_score": cleanliness_score,
        },
        "penalties_breakdown": {
            "cycle_penalty": round(cycle_penalty, 2),
            "coupling_penalty": round(coupling_penalty, 2),
            "complexity_penalty": round(complexity_penalty, 2),
            "nesting_penalty": round(nesting_penalty, 2),
            "duplication_penalty": round(dup_penalty, 2),
            "smell_penalty": round(smell_penalty, 2),
        },
        "complexity_metrics": {
            "average_complexity": round(avg_complexity, 2),
            "maximum_complexity": max_complexity,
            "average_nesting_depth": round(avg_nesting, 2),
            "complexity_distribution": complexity_distribution,
        },
    }
