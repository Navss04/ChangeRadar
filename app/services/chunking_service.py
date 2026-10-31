"""Code chunking service: prepares AST symbols into contextual embedding segments."""

import logging
from dataclasses import dataclass
from typing import Any, List

from app.services.embedding_service import BaseEmbeddingProvider, get_embedding_provider

logger = logging.getLogger(__name__)


@dataclass
class PreparedChunk:
    symbol_id: str
    chunk_index: int
    chunk_text: str
    embedding: List[float]


class ChunkingService:
    """Chunks code symbols and generates embeddings for semantic retrieval."""

    def __init__(self, embedding_provider: BaseEmbeddingProvider | None = None, max_lines_per_chunk: int = 40):
        self.embedding_provider = embedding_provider or get_embedding_provider()
        self.max_lines_per_chunk = max_lines_per_chunk

    def chunk_symbol(self, symbol: Any) -> List[PreparedChunk]:
        """Convert a code symbol (CodeSymbol or ParsedSymbol) into one or more chunks."""
        sym_id = str(getattr(symbol, "id", getattr(symbol, "name", "unknown")))
        sym_name = getattr(symbol, "symbol_name", getattr(symbol, "name", ""))
        file_path = getattr(symbol, "file_path", "")
        signature = getattr(symbol, "signature", "") or ""
        docstring = getattr(symbol, "docstring", "") or ""
        source_code = getattr(symbol, "source_code", "") or ""

        # Base contextual header
        header = f"File: {file_path}\nSymbol: {sym_name}"
        if signature:
            header += f"\nSignature: {signature}"
        if docstring:
            header += f"\nDocstring: {docstring}"

        chunks_text: List[str] = []

        if not source_code.strip():
            chunks_text.append(header)
        else:
            lines = source_code.splitlines()
            if len(lines) <= self.max_lines_per_chunk:
                chunks_text.append(f"{header}\nCode:\n{source_code}")
            else:
                # Multi-chunk sliding window
                step = max(10, self.max_lines_per_chunk - 10)
                for i in range(0, len(lines), step):
                    window = "\n".join(lines[i : i + self.max_lines_per_chunk])
                    chunks_text.append(f"{header}\nCode (lines {i+1}-{i+len(lines[i:i+self.max_lines_per_chunk])}):\n{window}")

        # Batch embed all chunks for this symbol
        embeddings = self.embedding_provider.embed_batch(chunks_text)

        prepared: List[PreparedChunk] = []
        for idx, (txt, emb) in enumerate(zip(chunks_text, embeddings)):
            prepared.append(
                PreparedChunk(
                    symbol_id=sym_id,
                    chunk_index=idx,
                    chunk_text=txt,
                    embedding=emb,
                )
            )

        return prepared
