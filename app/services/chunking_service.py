"""Code chunking service: prepares AST symbols into contextual embedding segments."""

import hashlib
import logging
from dataclasses import dataclass
from typing import Any, List, Optional

from app.services.embedding_service import BaseEmbeddingProvider, get_embedding_provider

logger = logging.getLogger(__name__)


@dataclass
class ChunkSpec:
    """Unembedded chunk text with line metadata and deterministic content hash."""

    symbol_id: str
    chunk_index: int
    chunk_text: str
    content_hash: str
    file_path: str
    symbol_name: str
    symbol_type: str
    start_line: int
    end_line: int


@dataclass
class PreparedChunk:
    symbol_id: str
    chunk_index: int
    chunk_text: str
    embedding: List[float]
    content_hash: str = ""
    start_line: int = 0
    end_line: int = 0


class ChunkingService:
    """Chunks code symbols and generates embeddings for semantic retrieval."""

    def __init__(
        self,
        embedding_provider: Optional[BaseEmbeddingProvider] = None,
        max_lines_per_chunk: int = 40,
    ):
        self.embedding_provider = embedding_provider
        self.max_lines_per_chunk = max_lines_per_chunk

    def _get_provider(self) -> BaseEmbeddingProvider:
        if self.embedding_provider is None:
            self.embedding_provider = get_embedding_provider()
        return self.embedding_provider

    @staticmethod
    def compute_content_hash(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def build_chunk_specs(self, symbol: Any) -> List[ChunkSpec]:
        """Split an AST symbol into contextual chunk specs without embedding yet."""
        sym_id = str(getattr(symbol, "id", getattr(symbol, "name", "unknown")))
        sym_name = getattr(symbol, "symbol_name", getattr(symbol, "name", ""))
        sym_type = getattr(symbol, "symbol_type", "function") or "function"
        file_path = getattr(symbol, "file_path", "") or ""
        signature = getattr(symbol, "signature", "") or ""
        docstring = getattr(symbol, "docstring", "") or ""
        source_code = getattr(symbol, "source_code", "") or ""
        base_start = int(getattr(symbol, "start_line", 1) or 1)
        base_end = int(getattr(symbol, "end_line", base_start) or base_start)

        header = f"File: {file_path}\nSymbol: {sym_name}"
        if signature:
            header += f"\nSignature: {signature}"
        if docstring:
            header += f"\nDocstring: {docstring}"

        segments: List[tuple[str, int, int]] = []
        if not source_code.strip():
            segments.append((header, base_start, base_end))
        else:
            lines = source_code.splitlines()
            if len(lines) <= self.max_lines_per_chunk:
                segments.append((f"{header}\nCode:\n{source_code}", base_start, base_end))
            else:
                step = max(10, self.max_lines_per_chunk - 10)
                for i in range(0, len(lines), step):
                    slice_lines = lines[i : i + self.max_lines_per_chunk]
                    seg_start = base_start + i
                    seg_end = base_start + i + len(slice_lines) - 1
                    window = "\n".join(slice_lines)
                    segments.append(
                        (f"{header}\nCode (lines {seg_start}-{seg_end}):\n{window}", seg_start, seg_end)
                    )

        specs: List[ChunkSpec] = []
        for idx, (txt, s_line, e_line) in enumerate(segments):
            specs.append(
                ChunkSpec(
                    symbol_id=sym_id,
                    chunk_index=idx,
                    chunk_text=txt,
                    content_hash=self.compute_content_hash(txt),
                    file_path=file_path,
                    symbol_name=sym_name,
                    symbol_type=sym_type,
                    start_line=s_line,
                    end_line=e_line,
                )
            )
        return specs

    def chunk_symbol(self, symbol: Any) -> List[PreparedChunk]:
        """Convert a code symbol into one or more embedded chunks."""
        specs = self.build_chunk_specs(symbol)
        if not specs:
            return []
        provider = self._get_provider()
        embeddings = provider.embed_batch([s.chunk_text for s in specs])
        return [
            PreparedChunk(
                symbol_id=spec.symbol_id,
                chunk_index=spec.chunk_index,
                chunk_text=spec.chunk_text,
                embedding=emb,
                content_hash=spec.content_hash,
                start_line=spec.start_line,
                end_line=spec.end_line,
            )
            for spec, emb in zip(specs, embeddings)
        ]
