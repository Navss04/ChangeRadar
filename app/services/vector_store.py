"""Persistent ChromaDB vector storage for ChangeRadar code chunks."""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class VectorChunkRecord:
    """Payload stored in ChromaDB alongside CodeChunk SQLite metadata."""

    chunk_id: str
    repository_id: str
    symbol_id: str
    commit_hash: str
    file_path: str
    symbol_name: str
    symbol_type: str
    start_line: int
    end_line: int
    chunk_index: int
    content_hash: str
    embedding_model: str
    embedding_dim: int
    chunk_text: str
    embedding: List[float]


@dataclass
class VectorSearchHit:
    """Single semantic candidate returned by ChromaDB."""

    chunk_id: str
    symbol_id: str
    repository_id: str
    commit_hash: str
    file_path: str
    symbol_name: str
    symbol_type: str
    start_line: int
    end_line: int
    chunk_text: str
    similarity_score: float
    embedding_model: str
    relationship_source: str = "SEMANTIC_CANDIDATE"


class ChromaVectorStore:
    """Persistent ChromaDB store with repository/commit filtering and dimension safety."""

    def __init__(self, persist_dir: str | None = None):
        self.persist_dir = str(Path(persist_dir or settings.CHROMA_PERSIST_DIR).resolve())
        Path(self.persist_dir).mkdir(parents=True, exist_ok=True)
        self._client = None

    def _get_client(self):
        if self._client is None:
            import chromadb

            self._client = chromadb.PersistentClient(path=self.persist_dir)
        return self._client

    @staticmethod
    def _collection_name(embedding_dim: int) -> str:
        # Dimension-scoped collections prevent dimension mismatch crashes on model changes
        return f"changeradar_chunks_{embedding_dim}"

    def _get_collection(self, embedding_dim: int):
        client = self._get_client()
        return client.get_or_create_collection(
            name=self._collection_name(embedding_dim),
            metadata={"hnsw:space": "cosine", "embedding_dim": int(embedding_dim)},
        )

    def _list_chunk_collections(self) -> List[Any]:
        client = self._get_client()
        cols = client.list_collections()
        out = []
        for c in cols:
            name = getattr(c, "name", str(c))
            if name.startswith("changeradar_chunks_"):
                out.append(client.get_collection(name=name))
        return out

    def upsert_chunks(self, records: List[VectorChunkRecord]) -> int:
        """Upsert chunk embeddings deterministically by chunk_id (prevents duplicates)."""
        if not records:
            return 0

        by_dim: Dict[int, List[VectorChunkRecord]] = {}
        for rec in records:
            by_dim.setdefault(rec.embedding_dim, []).append(rec)

        total = 0
        batch_size = 1000
        for dim, group in by_dim.items():
            col = self._get_collection(dim)
            for i in range(0, len(group), batch_size):
                subgroup = group[i : i + batch_size]
                col.upsert(
                    ids=[r.chunk_id for r in subgroup],
                    embeddings=[r.embedding for r in subgroup],
                    documents=[r.chunk_text for r in subgroup],
                    metadatas=[
                        {
                            "repository_id": r.repository_id,
                            "symbol_id": r.symbol_id,
                            "commit_hash": r.commit_hash,
                            "file_path": r.file_path,
                            "symbol_name": r.symbol_name,
                            "symbol_type": r.symbol_type,
                            "start_line": int(r.start_line),
                            "end_line": int(r.end_line),
                            "chunk_index": int(r.chunk_index),
                            "content_hash": r.content_hash,
                            "embedding_model": r.embedding_model,
                            "embedding_dim": int(r.embedding_dim),
                        }
                        for r in subgroup
                    ],
                )
            total += len(group)
        return total

    def delete_repository(self, repository_id: str) -> None:
        """Delete all vectors belonging to a repository across all dimension collections."""
        for col in self._list_chunk_collections():
            try:
                col.delete(where={"repository_id": repository_id})
            except Exception as exc:
                logger.warning("Chroma delete_repository warning (%s): %s", col.name, exc)

    def delete_by_ids(self, chunk_ids: List[str], embedding_dim: Optional[int] = None) -> None:
        """Delete specific chunk IDs (e.g. removed symbols during incremental reindexing)."""
        if not chunk_ids:
            return
        cols = [self._get_collection(embedding_dim)] if embedding_dim else self._list_chunk_collections()
        batch_size = 1000
        for col in cols:
            for i in range(0, len(chunk_ids), batch_size):
                sub_ids = chunk_ids[i : i + batch_size]
                try:
                    col.delete(ids=sub_ids)
                except Exception as exc:
                    logger.warning("Chroma delete_by_ids warning (%s): %s", col.name, exc)

    def query(
        self,
        query_embedding: List[float],
        repository_id: str,
        commit_hash: Optional[str] = None,
        top_k: int = 5,
        min_similarity: float = 0.25,
        exclude_symbol_ids: Optional[set[str]] = None,
    ) -> List[VectorSearchHit]:
        """Query ChromaDB with strict repository and optional commit filtering."""
        if not query_embedding:
            return []

        dim = len(query_embedding)
        col = self._get_collection(dim)
        if col.count() == 0:
            return []

        where_filter: Dict[str, Any] = {"repository_id": repository_id}
        if commit_hash:
            where_filter = {
                "$and": [
                    {"repository_id": repository_id},
                    {"commit_hash": commit_hash},
                ]
            }

        # Over-fetch slightly so symbol-level deduplication still yields top_k unique symbols
        n_results = min(max(top_k * 3, top_k), max(1, col.count()))
        res = col.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            where=where_filter,
            include=["documents", "metadatas", "distances"],
        )

        ids_list = (res.get("ids") or [[]])[0]
        docs_list = (res.get("documents") or [[]])[0]
        metas_list = (res.get("metadatas") or [[]])[0]
        dists_list = (res.get("distances") or [[]])[0]

        exclude = exclude_symbol_ids or set()
        best_by_symbol: Dict[str, VectorSearchHit] = {}

        for cid, doc, meta, dist in zip(ids_list, docs_list, metas_list, dists_list):
            sym_id = str(meta.get("symbol_id", ""))
            if not sym_id or sym_id in exclude:
                continue

            similarity = max(0.0, min(1.0, 1.0 - float(dist)))
            if similarity < min_similarity:
                continue

            hit = VectorSearchHit(
                chunk_id=str(cid),
                symbol_id=sym_id,
                repository_id=str(meta.get("repository_id", repository_id)),
                commit_hash=str(meta.get("commit_hash", "")),
                file_path=str(meta.get("file_path", "")),
                symbol_name=str(meta.get("symbol_name", "")),
                symbol_type=str(meta.get("symbol_type", "function")),
                start_line=int(meta.get("start_line", 0)),
                end_line=int(meta.get("end_line", 0)),
                chunk_text=str(doc or ""),
                similarity_score=round(similarity, 4),
                embedding_model=str(meta.get("embedding_model", "")),
                relationship_source="SEMANTIC_CANDIDATE",
            )

            prev = best_by_symbol.get(sym_id)
            if prev is None or hit.similarity_score > prev.similarity_score:
                best_by_symbol[sym_id] = hit

        ranked = sorted(best_by_symbol.values(), key=lambda h: h.similarity_score, reverse=True)
        return ranked[:top_k]

    def get_repository_stats(self, repository_id: str) -> Dict[str, Any]:
        """Return persistent vector counts per dimension collection for a repository."""
        total_vectors = 0
        dimensions: List[int] = []
        for col in self._list_chunk_collections():
            try:
                got = col.get(where={"repository_id": repository_id}, include=[])
                cnt = len(got.get("ids") or [])
                if cnt > 0:
                    total_vectors += cnt
                    dim = (col.metadata or {}).get("embedding_dim")
                    if isinstance(dim, int):
                        dimensions.append(dim)
            except Exception:
                pass
        return {
            "persist_dir": self.persist_dir,
            "total_vectors": total_vectors,
            "dimensions": sorted(set(dimensions)),
        }
