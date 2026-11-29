"""Phase 9 Step 1 Tests: Persistent ChromaDB storage, incremental indexing, and explicit embedding config."""

import uuid
from pathlib import Path
from typing import List

import pytest

from app.database import SessionLocal, init_db
from app.models.code_chunk import CodeChunk
from app.models.code_symbol import CodeSymbol
from app.models.repository import Repository
from app.services.embedding_service import (
    BaseEmbeddingProvider,
    EmbeddingModelUnavailableError,
    SentenceTransformerEmbeddingProvider,
    get_embedding_provider,
)
from app.services.indexer_service import (
    delete_symbols_safely,
    index_symbol_chunks,
    reindex_repository_embeddings,
)
from app.services.vector_store import ChromaVectorStore


class CountingStubEmbeddingProvider(BaseEmbeddingProvider):
    """Deterministic 384-dim stub that counts embed_batch calls to verify incremental reuse."""

    def __init__(self, dim: int = 384, model_id: str = "stub-minilm-v2"):
        self._dim = dim
        self._model_id = model_id
        self.embed_calls = 0

    @property
    def dimension(self) -> int:
        return self._dim

    @property
    def model_identifier(self) -> str:
        return self._model_id

    def embed_text(self, text: str) -> List[float]:
        vec = [0.0] * self._dim
        for idx, ch in enumerate(text.encode("utf-8")):
            vec[(ch + idx) % self._dim] += 1.0
        norm = sum(x * x for x in vec) ** 0.5 or 1.0
        return [x / norm for x in vec]

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        self.embed_calls += len(texts)
        return [self.embed_text(t) for t in texts]


def test_explicit_semantic_provider_does_not_fallback_to_hash():
    provider = get_embedding_provider()
    assert isinstance(provider, SentenceTransformerEmbeddingProvider)
    assert provider.model_identifier == "all-MiniLM-L6-v2"

    bad = SentenceTransformerEmbeddingProvider(model_name="nonexistent/invalid-model-xyz-999")
    with pytest.raises(EmbeddingModelUnavailableError):
        bad.embed_text("def foo(): pass")


def test_persistent_chroma_incremental_indexing_and_dimension_safety(tmp_path: Path):
    init_db()
    db = SessionLocal()
    repo_id = str(uuid.uuid4())
    chroma_dir = str(tmp_path / "chroma")

    try:
        repo = Repository(
            id=repo_id,
            name="rag_storage_test",
            owner="test",
            url=f"https://github.com/test/rag_{repo_id[:8]}",
            branch="main",
            commit_sha="commit_v1",
            status="indexed",
        )
        db.add(repo)
        db.commit()

        sym1 = CodeSymbol(
            id=str(uuid.uuid4()),
            repository_id=repo_id,
            file_path="src/billing.py",
            symbol_name="calculate_tax",
            symbol_type="function",
            start_line=1,
            end_line=4,
            signature="def calculate_tax(amount)",
            source_code="def calculate_tax(amount):\n    return amount * 0.2",
        )
        sym2 = CodeSymbol(
            id=str(uuid.uuid4()),
            repository_id=repo_id,
            file_path="src/auth.py",
            symbol_name="verify_token",
            symbol_type="function",
            start_line=10,
            end_line=14,
            signature="def verify_token(tok)",
            source_code="def verify_token(tok):\n    return bool(tok)",
        )
        db.add_all([sym1, sym2])
        db.commit()

        provider = CountingStubEmbeddingProvider(dim=384, model_id="all-MiniLM-L6-v2")
        store = ChromaVectorStore(persist_dir=chroma_dir)

        stats1 = index_symbol_chunks(
            repo_id=repo_id,
            commit_hash="commit_v1",
            symbols=[sym1, sym2],
            db=db,
            embedding_provider=provider,
            vector_store=store,
        )
        db.commit()
        assert stats1["total_chunks"] == 2
        assert stats1["generated_embeddings"] == 2
        assert stats1["reused_embeddings"] == 0
        assert provider.embed_calls == 2

        # Verify persistence across a fresh ChromaVectorStore instance (simulating restart)
        restarted_store = ChromaVectorStore(persist_dir=chroma_dir)
        persist_stats = restarted_store.get_repository_stats(repo_id)
        assert persist_stats["total_vectors"] == 2
        assert persist_stats["dimensions"] == [384]

        # Reindex unchanged repo -> must reuse 100% of embeddings and avoid duplicates
        stats2 = reindex_repository_embeddings(
            repo_id=repo_id,
            db=db,
            embedding_provider=provider,
            vector_store=restarted_store,
        )
        assert stats2["total_chunks"] == 2
        assert stats2["reused_embeddings"] == 2
        assert stats2["generated_embeddings"] == 0
        assert provider.embed_calls == 2
        assert restarted_store.get_repository_stats(repo_id)["total_vectors"] == 2

        # Modify sym1, delete file containing sym2 -> only sym1 re-embedded, sym2 + its chunks removed safely
        sym1.source_code = "def calculate_tax(amount):\n    return amount * 0.25"
        deleted = delete_symbols_safely([sym2.id], db=db, vector_store=restarted_store)
        assert deleted == 1
        db.commit()

        stats3 = reindex_repository_embeddings(
            repo_id=repo_id,
            db=db,
            embedding_provider=provider,
            vector_store=restarted_store,
        )
        assert stats3["total_chunks"] == 1
        assert stats3["generated_embeddings"] == 1
        assert restarted_store.get_repository_stats(repo_id)["total_vectors"] == 1

        # Dimension change (e.g., 384 -> 768) handled safely without Chroma crash
        provider_768 = CountingStubEmbeddingProvider(dim=768, model_id="bge-base-768")
        stats4 = reindex_repository_embeddings(
            repo_id=repo_id,
            db=db,
            embedding_provider=provider_768,
            vector_store=restarted_store,
        )
        assert stats4["generated_embeddings"] == 1
        assert restarted_store.get_repository_stats(repo_id)["dimensions"] == [768]
    finally:
        db.rollback()
        delete_symbols_safely(
            [s[0] for s in db.query(CodeSymbol.id).filter(CodeSymbol.repository_id == repo_id).all()],
            db=db,
        )
        db.query(Repository).filter(Repository.id == repo_id).delete(synchronize_session=False)
        db.commit()
        db.close()
