"""Tests for evaluation metrics functions."""

import pytest
from app.evaluation.metrics import (
    evidence_validity_score,
    f1_score,
    precision_at_k,
    recall_at_k,
    unsupported_claim_rate,
)


def test_precision_at_k():
    predicted = ["a", "b", "c", "d", "e"]
    ground_truth = {"a", "c", "z"}

    # Top 3: ["a", "b", "c"] -> 2 in truth -> 2/3 = 0.6667
    assert precision_at_k(predicted, ground_truth, 3) == 0.6667
    # Top 1: ["a"] -> 1/1 = 1.0
    assert precision_at_k(predicted, ground_truth, 1) == 1.0
    # Empty
    assert precision_at_k([], ground_truth, 3) == 0.0


def test_recall_at_k():
    predicted = ["a", "b", "c"]
    ground_truth = {"a", "c", "x", "y"}  # total 4

    # Top 3 contains "a" and "c" (2 out of 4) -> 2/4 = 0.5
    assert recall_at_k(predicted, ground_truth, 3) == 0.5
    assert recall_at_k(predicted, set(), 3) == 1.0
    assert recall_at_k([], ground_truth, 3) == 0.0


def test_f1_score():
    assert f1_score(1.0, 1.0) == 1.0
    assert f1_score(0.0, 0.0) == 0.0
    # p=0.5, r=0.5 -> 0.5
    assert f1_score(0.5, 0.5) == 0.5


def test_evidence_validity_and_unsupported_rate():
    cited = ["func_a", "func_b", "hallucinated_c"]
    repo_symbols = {"func_a", "func_b", "func_z"}

    # 2 out of 3 valid
    assert evidence_validity_score(cited, repo_symbols) == 0.6667
    # 1 out of 3 unsupported
    assert unsupported_claim_rate(cited, repo_symbols) == 0.3333

    # All valid
    assert evidence_validity_score(["func_a"], repo_symbols) == 1.0
    assert unsupported_claim_rate(["func_a"], repo_symbols) == 0.0
