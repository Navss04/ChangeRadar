"""Tests for embedding service and providers."""

import pytest
from app.services.embedding_service import (
    LocalFeatureEmbeddingProvider,
    get_embedding_provider,
)


def test_local_embedding_provider_dimension():
    provider = LocalFeatureEmbeddingProvider(dimension=128)
    assert provider.dimension == 128


def test_local_embedding_provider_embed_text():
    provider = LocalFeatureEmbeddingProvider(dimension=64)
    vec = provider.embed_text("def calculate_shipping(weight: float): pass")
    assert isinstance(vec, list)
    assert len(vec) == 64
    # Check normalization (unit norm ~ 1.0)
    norm = sum(x**2 for x in vec) ** 0.5
    assert abs(norm - 1.0) < 1e-4


def test_local_embedding_deterministic():
    provider = LocalFeatureEmbeddingProvider(dimension=64)
    text = "class OrderProcessor: def process(): pass"
    vec1 = provider.embed_text(text)
    vec2 = provider.embed_text(text)
    assert vec1 == vec2


def test_local_embedding_batch():
    provider = LocalFeatureEmbeddingProvider(dimension=32)
    texts = ["func_a()", "func_b()", "func_c()"]
    vecs = provider.embed_batch(texts)
    assert len(vecs) == 3
    assert len(vecs[0]) == 32


def test_factory_fallback():
    provider = get_embedding_provider()
    assert provider is not None
    assert provider.dimension > 0
