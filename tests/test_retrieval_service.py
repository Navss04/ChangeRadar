"""Tests for semantic retrieval and hybrid search."""

import pytest
from dataclasses import dataclass
from app.models.code_chunk import CodeChunk
from app.services.embedding_service import LocalFeatureEmbeddingProvider
from app.services.retrieval_service import RetrievalService


@dataclass
class DummySymbol:
    id: str
    symbol_name: str
    file_path: str
    symbol_type: str = "function"
    signature: str = ""
    docstring: str = ""


def test_semantic_retrieval_search_similar():
    provider = LocalFeatureEmbeddingProvider(dimension=64)
    service = RetrievalService(embedding_provider=provider)

    # Embed dummy chunks
    text_shipping = "calculate shipping rates and freight logistics based on weight"
    text_tax = "compute federal and local sales tax on total amount"
    text_test = "test shipping calculation verifies weight boundary conditions"

    chunks = [
        CodeChunk(id="c1", symbol_id="s_shipping", chunk_text=text_shipping, chunk_index=0, embedding=provider.embed_text(text_shipping)),
        CodeChunk(id="c2", symbol_id="s_tax", chunk_text=text_tax, chunk_index=0, embedding=provider.embed_text(text_tax)),
        CodeChunk(id="c3", symbol_id="s_test", chunk_text=text_test, chunk_index=0, embedding=provider.embed_text(text_test)),
    ]

    symbols = {
        "s_shipping": DummySymbol("s_shipping", "calculate_shipping", "src/shipping.py"),
        "s_tax": DummySymbol("s_tax", "calculate_tax", "src/tax.py"),
        "s_test": DummySymbol("s_test", "test_shipping_calculation", "tests/test_shipping.py"),
    }

    # Query related to shipping logistics
    results = service.search_similar(
        query="shipping freight rate",
        chunks=chunks,
        symbol_lookup=symbols,
        top_k=2,
        min_similarity=0.1,
    )

    assert len(results) > 0
    top_symbol = results[0]
    assert top_symbol.symbol_id in ("s_shipping", "s_test")
    assert top_symbol.similarity_score > 0.0


def test_find_implicit_dependencies():
    provider = LocalFeatureEmbeddingProvider(dimension=64)
    service = RetrievalService(embedding_provider=provider)

    modified_sym = DummySymbol(
        "s_mod", "calculate_shipping", "src/shipping.py", docstring="Calculates shipping cost"
    )

    text_unconnected_test = "tests for shipping package logistics calculation"
    chunk = CodeChunk(
        id="c_test",
        symbol_id="s_unconnected_test",
        chunk_text=text_unconnected_test,
        chunk_index=0,
        embedding=provider.embed_text(text_unconnected_test),
    )

    symbols = {
        "s_mod": modified_sym,
        "s_unconnected_test": DummySymbol("s_unconnected_test", "test_logistics", "tests/test_logistics.py"),
    }

    implicit = service.find_implicit_dependencies(
        modified_symbols=[modified_sym],
        static_affected_ids={"s_mod"},
        all_chunks=[chunk],
        symbol_lookup=symbols,
        top_k=5,
    )

    assert "related_tests" in implicit
    assert any(t.symbol_id == "s_unconnected_test" for t in implicit["related_tests"])
