"""Evaluation metrics for ChangeRadar impact assessment models."""

from dataclasses import dataclass, field
from typing import Dict, List, Set


@dataclass
class EvaluationMetrics:
    precision_at_k: Dict[int, float] = field(default_factory=dict)
    recall_at_k: Dict[int, float] = field(default_factory=dict)
    f1_at_k: Dict[int, float] = field(default_factory=dict)
    evidence_validity: float = 1.0
    unsupported_claim_rate: float = 0.0
    latency_ms: float = 0.0


def precision_at_k(predicted: List[str], ground_truth: Set[str], k: int) -> float:
    """Calculate Precision@K: fraction of top-k predictions that are in ground truth."""
    if k <= 0 or not predicted:
        return 0.0
    top_k = predicted[:k]
    relevant_retrieved = sum(1 for p in top_k if p in ground_truth)
    return round(relevant_retrieved / len(top_k), 4)


def recall_at_k(predicted: List[str], ground_truth: Set[str], k: int) -> float:
    """Calculate Recall@K: fraction of ground truth items retrieved in top-k."""
    if not ground_truth:
        return 1.0
    if k <= 0 or not predicted:
        return 0.0
    top_k = predicted[:k]
    relevant_retrieved = sum(1 for p in top_k if p in ground_truth)
    return round(relevant_retrieved / len(ground_truth), 4)


def f1_score(precision: float, recall: float) -> float:
    """Harmonic mean of precision and recall."""
    if precision + recall < 1e-9:
        return 0.0
    return round(2 * (precision * recall) / (precision + recall), 4)


def evidence_validity_score(cited_symbols: List[str], repository_symbols: Set[str]) -> float:
    """Fraction of cited symbol references that genuinely exist in repository AST."""
    if not cited_symbols:
        return 1.0
    valid = sum(1 for s in cited_symbols if s in repository_symbols or s.split(".")[-1] in repository_symbols)
    return round(valid / len(cited_symbols), 4)


def unsupported_claim_rate(cited_symbols: List[str], repository_symbols: Set[str]) -> float:
    """Fraction of cited symbol references that are non-existent (hallucinations)."""
    if not cited_symbols:
        return 0.0
    unsupported = sum(1 for s in cited_symbols if s not in repository_symbols and s.split(".")[-1] not in repository_symbols)
    return round(unsupported / len(cited_symbols), 4)
