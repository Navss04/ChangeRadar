"""Tests for code chunking service."""

import pytest
from dataclasses import dataclass
from app.services.chunking_service import ChunkingService


@dataclass
class DummyCodeSymbol:
    id: str = "sym-123"
    name: str = "calculate_shipping"
    symbol_name: str = "calculate_shipping"
    file_path: str = "src/shipping.py"
    signature: str = "def calculate_shipping(weight: float, distance: float) -> float"
    docstring: str = "Calculate shipping costs."
    source_code: str = "def calculate_shipping(weight, distance):\n    return weight * 2.5\n"


def test_chunk_symbol_single():
    chunker = ChunkingService()
    sym = DummyCodeSymbol()
    chunks = chunker.chunk_symbol(sym)

    assert len(chunks) >= 1
    ch = chunks[0]
    assert ch.symbol_id == "sym-123"
    assert ch.chunk_index == 0
    assert "calculate_shipping" in ch.chunk_text
    assert len(ch.embedding) > 0


def test_chunk_symbol_sliding_window():
    chunker = ChunkingService(max_lines_per_chunk=10)
    long_code = "\n".join([f"    line_{i} = {i}" for i in range(35)])
    sym = DummyCodeSymbol(source_code=f"def long_function():\n{long_code}")

    chunks = chunker.chunk_symbol(sym)
    assert len(chunks) > 1
    assert chunks[0].chunk_index == 0
    assert chunks[1].chunk_index == 1
