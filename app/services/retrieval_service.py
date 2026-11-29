"""Semantic retrieval service: vector search and hybrid blast-radius retrieval."""

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set

import numpy as np

from app.models.code_chunk import CodeChunk
from app.models.code_symbol import CodeSymbol
from app.services.embedding_service import BaseEmbeddingProvider, get_embedding_provider
from app.services.impact_engine import ImpactEngine
from app.services.vector_store import ChromaVectorStore

logger = logging.getLogger(__name__)


@dataclass
class SemanticRetrievalResult:
    symbol_id: str
    symbol_name: str
    file_path: str
    symbol_type: str
    similarity_score: float
    matched_chunk_text: str
    is_test: bool
    start_line: int = 0
    end_line: int = 0
    commit_hash: str = ""
    relationship_source: str = "SEMANTIC_CANDIDATE"


class RetrievalService:
    """Performs semantic similarity search over indexed code chunks."""

    def __init__(
        self,
        embedding_provider: BaseEmbeddingProvider | None = None,
        vector_store: ChromaVectorStore | None = None,
    ):
        self.embedding_provider = embedding_provider or get_embedding_provider()
        self._vector_store = vector_store

    def _get_vector_store(self) -> ChromaVectorStore:
        if self._vector_store is None:
            self._vector_store = ChromaVectorStore()
        return self._vector_store

    @staticmethod
    def _cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
        norm_a = np.linalg.norm(vec_a)
        norm_b = np.linalg.norm(vec_b)
        if norm_a < 1e-9 or norm_b < 1e-9:
            return 0.0
        return float(np.dot(vec_a, vec_b) / (norm_a * norm_b))

    def search_similar(
        self,
        query: str,
        chunks: List[CodeChunk],
        symbol_lookup: Dict[str, CodeSymbol],
        top_k: int = 5,
        min_similarity: float = 0.25,
        exclude_symbol_ids: Set[str] | None = None,
    ) -> List[SemanticRetrievalResult]:
        """Perform vector similarity search against candidate code chunks."""
        if not chunks or not query.strip():
            return []

        exclude = exclude_symbol_ids or set()
        query_vec = np.array(self.embedding_provider.embed_text(query), dtype=np.float32)

        # Track best score per symbol_id
        best_symbol_matches: Dict[str, tuple[float, str]] = {}

        for ch in chunks:
            if not ch.embedding or ch.symbol_id in exclude:
                continue

            chunk_vec = np.array(ch.embedding, dtype=np.float32)
            score = self._cosine_similarity(query_vec, chunk_vec)

            if score >= min_similarity:
                prev_best = best_symbol_matches.get(ch.symbol_id, (-1.0, ""))
                if score > prev_best[0]:
                    best_symbol_matches[ch.symbol_id] = (score, ch.chunk_text)

        # Convert to result objects
        results: List[SemanticRetrievalResult] = []
        for sym_id, (score, chunk_txt) in best_symbol_matches.items():
            sym_obj = symbol_lookup.get(sym_id)
            if not sym_obj:
                continue

            sym_name = getattr(sym_obj, "symbol_name", getattr(sym_obj, "name", sym_id))
            fpath = getattr(sym_obj, "file_path", "")
            stype = getattr(sym_obj, "symbol_type", "function")
            is_test = ImpactEngine.is_test_symbol(fpath, sym_name)

            results.append(
                SemanticRetrievalResult(
                    symbol_id=sym_id,
                    symbol_name=sym_name,
                    file_path=fpath,
                    symbol_type=stype,
                    similarity_score=round(score, 4),
                    matched_chunk_text=chunk_txt,
                    is_test=is_test,
                )
            )

        results.sort(key=lambda r: r.similarity_score, reverse=True)
        return results[:top_k]

    def find_implicit_dependencies(
        self,
        modified_symbols: List[CodeSymbol],
        static_affected_ids: Set[str],
        all_chunks: List[CodeChunk],
        symbol_lookup: Dict[str, CodeSymbol],
        top_k: int = 5,
    ) -> Dict[str, List[SemanticRetrievalResult]]:
        """Find semantically related symbols and tests NOT found by the static call graph.

        Returns:
            {"related_components": [...], "related_tests": [...]}
        """
        exclude_ids = set(static_affected_ids)
        for m in modified_symbols:
            exclude_ids.add(getattr(m, "id", ""))

        # Build query context from modified symbols
        query_parts = []
        for m in modified_symbols:
            name = getattr(m, "symbol_name", "")
            doc = getattr(m, "docstring", "") or ""
            sig = getattr(m, "signature", "") or ""
            query_parts.append(f"{name} {sig} {doc}")

        combined_query = "\n".join(query_parts)
        if not combined_query.strip():
            return {"related_components": [], "related_tests": []}

        matches = self.search_similar(
            query=combined_query,
            chunks=all_chunks,
            symbol_lookup=symbol_lookup,
            top_k=top_k * 2,
            min_similarity=0.30,
            exclude_symbol_ids=exclude_ids,
        )

        related_components = [m for m in matches if not m.is_test][:top_k]
        related_tests = [m for m in matches if m.is_test][:top_k]

        return {
            "related_components": related_components,
            "related_tests": related_tests,
        }

    def search_persistent(
        self,
        query: str,
        repository_id: str,
        commit_hash: Optional[str] = None,
        top_k: int = 5,
        min_similarity: float = 0.25,
        exclude_symbol_ids: Optional[Set[str]] = None,
    ) -> List[SemanticRetrievalResult]:
        """Perform persistent semantic search in ChromaDB scoped to repository and optional commit."""
        if not query or not query.strip() or not repository_id:
            return []

        query_vec = self.embedding_provider.embed_text(query)
        hits = self._get_vector_store().query(
            query_embedding=query_vec,
            repository_id=repository_id,
            commit_hash=commit_hash,
            top_k=top_k,
            min_similarity=min_similarity,
            exclude_symbol_ids=exclude_symbol_ids,
        )

        results: List[SemanticRetrievalResult] = []
        for hit in hits:
            is_test = ImpactEngine.is_test_symbol(hit.file_path, hit.symbol_name)
            results.append(
                SemanticRetrievalResult(
                    symbol_id=hit.symbol_id,
                    symbol_name=hit.symbol_name,
                    file_path=hit.file_path,
                    symbol_type=hit.symbol_type,
                    similarity_score=hit.similarity_score,
                    matched_chunk_text=hit.chunk_text,
                    is_test=is_test,
                    start_line=hit.start_line,
                    end_line=hit.end_line,
                    commit_hash=hit.commit_hash,
                    relationship_source=hit.relationship_source,
                )
            )
        return results

    def retrieve_for_changed_symbols(
        self,
        repository_id: str,
        modified_symbols: List[CodeSymbol],
        static_affected_ids: Set[str],
        commit_hash: Optional[str] = None,
        top_k: int = 5,
        min_similarity: float = 0.30,
    ) -> Dict[str, List[SemanticRetrievalResult]]:
        """Retrieve semantically related components and tests from persistent ChromaDB."""
        exclude_ids = set(static_affected_ids)
        query_parts: List[str] = []

        for m in modified_symbols:
            sym_id = getattr(m, "id", "")
            if sym_id:
                exclude_ids.add(sym_id)
            name = getattr(m, "symbol_name", "")
            sig = getattr(m, "signature", "") or ""
            doc = getattr(m, "docstring", "") or ""
            src = (getattr(m, "source_code", "") or "")[:400]
            query_parts.append(f"{name} {sig} {doc} {src}".strip())

        combined_query = "\n".join(part for part in query_parts if part)
        if not combined_query.strip():
            return {"related_components": [], "related_tests": []}

        matches = self.search_persistent(
            query=combined_query,
            repository_id=repository_id,
            commit_hash=commit_hash,
            top_k=top_k * 2,
            min_similarity=min_similarity,
            exclude_symbol_ids=exclude_ids,
        )

        related_components = [m for m in matches if not m.is_test][:top_k]
        related_tests = [m for m in matches if m.is_test][:top_k]

        return {
            "related_components": related_components,
            "related_tests": related_tests,
        }
