"""Tests for persistent RAG retrieval with ChromaDB filtering, deduplication, and labeling."""

from pathlib import Path

from app.models.code_symbol import CodeSymbol
from app.services.embedding_service import BaseEmbeddingProvider
from app.services.retrieval_service import RetrievalService
from app.services.vector_store import ChromaVectorStore, VectorChunkRecord


class DeterministicKeywordEmbeddingProvider(BaseEmbeddingProvider):
    """Lightweight deterministic 4D embedding provider for retrieval unit tests."""

    @property
    def dimension(self) -> int:
        return 4

    @property
    def model_identifier(self) -> str:
        return "test-keyword-4d"

    def embed_text(self, text: str) -> list[float]:
        lower = (text or "").lower()
        vec = [
            1.0 if ("payment" in lower or "charge" in lower or "billing" in lower) else 0.05,
            1.0 if ("auth" in lower or "token" in lower or "login" in lower) else 0.05,
            1.0 if ("test" in lower or "pytest" in lower) else 0.05,
            0.2,
        ]
        norm = sum(v * v for v in vec) ** 0.5
        return [v / norm for v in vec]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_text(t) for t in texts]


def _make_record(
    chunk_id: str,
    repo_id: str,
    symbol_id: str,
    commit_hash: str,
    file_path: str,
    symbol_name: str,
    chunk_text: str,
    provider: BaseEmbeddingProvider,
    chunk_index: int = 0,
) -> VectorChunkRecord:
    return VectorChunkRecord(
        chunk_id=chunk_id,
        repository_id=repo_id,
        symbol_id=symbol_id,
        commit_hash=commit_hash,
        file_path=file_path,
        symbol_name=symbol_name,
        symbol_type="function",
        start_line=1,
        end_line=15,
        chunk_index=chunk_index,
        content_hash=f"hash-{chunk_id}",
        embedding_model=provider.model_identifier,
        embedding_dim=provider.dimension,
        chunk_text=chunk_text,
        embedding=provider.embed_text(chunk_text),
    )


def test_persistent_retrieval_filtering_dedup_and_labeling(tmp_path: Path):
    provider = DeterministicKeywordEmbeddingProvider()
    store = ChromaVectorStore(persist_dir=str(tmp_path / "chroma"))
    retrieval = RetrievalService(embedding_provider=provider, vector_store=store)

    records = [
        # Repo A, commit c1, payment symbol with two chunks (tests deduplication)
        _make_record(
            "c-pay-1",
            "repo-a",
            "sym-pay",
            "commit-1",
            "app/billing.py",
            "charge_customer",
            "charge_customer payment billing workflow",
            provider,
            chunk_index=0,
        ),
        _make_record(
            "c-pay-2",
            "repo-a",
            "sym-pay",
            "commit-1",
            "app/billing.py",
            "charge_customer",
            "secondary helper chunk for billing",
            provider,
            chunk_index=1,
        ),
        # Repo A, commit c1, test symbol related to payment
        _make_record(
            "c-test-pay",
            "repo-a",
            "sym-test-pay",
            "commit-1",
            "tests/test_billing.py",
            "test_charge_customer",
            "pytest test for payment charge_customer",
            provider,
        ),
        # Repo A, commit c1, unrelated auth symbol (below threshold for payment query)
        _make_record(
            "c-auth",
            "repo-a",
            "sym-auth",
            "commit-1",
            "app/auth.py",
            "verify_token",
            "auth token login verification",
            provider,
        ),
        # Repo A, commit c2, newer commit payment symbol
        _make_record(
            "c-pay-c2",
            "repo-a",
            "sym-pay-c2",
            "commit-2",
            "app/billing_v2.py",
            "charge_customer_v2",
            "charge_customer_v2 payment billing",
            provider,
        ),
        # Repo B, commit c1 (must be isolated from repo-a)
        _make_record(
            "c-repo-b",
            "repo-b",
            "sym-b-pay",
            "commit-1",
            "other/pay.py",
            "process_payment_b",
            "payment charge billing in repo b",
            provider,
        ),
    ]
    store.upsert_chunks(records)

    # 1. Repo + commit isolation + threshold + deduplication + SEMANTIC_CANDIDATE label
    hits = retrieval.search_persistent(
        query="payment billing charge",
        repository_id="repo-a",
        commit_hash="commit-1",
        top_k=5,
        min_similarity=0.80,
    )
    hit_ids = [h.symbol_id for h in hits]
    assert "sym-pay" in hit_ids
    assert hit_ids.count("sym-pay") == 1  # deduplicated
    assert "sym-b-pay" not in hit_ids  # repo isolation
    assert "sym-pay-c2" not in hit_ids  # commit isolation
    assert "sym-auth" not in hit_ids  # below similarity threshold
    assert all(h.relationship_source == "SEMANTIC_CANDIDATE" for h in hits)

    # 2. Top-K limit
    top1 = retrieval.search_persistent(
        query="payment billing charge",
        repository_id="repo-a",
        commit_hash="commit-1",
        top_k=1,
        min_similarity=0.50,
    )
    assert len(top1) == 1

    # 3. retrieve_for_changed_symbols excludes static/modified symbols and splits tests
    modified = CodeSymbol(
        id="sym-modified",
        repository_id="repo-a",
        file_path="app/checkout.py",
        symbol_name="checkout_order",
        symbol_type="function",
        docstring="Processes payment charge for order",
    )
    grouped = retrieval.retrieve_for_changed_symbols(
        repository_id="repo-a",
        modified_symbols=[modified],
        static_affected_ids={"sym-auth"},
        commit_hash="commit-1",
        top_k=5,
        min_similarity=0.50,
    )
    comp_ids = [c.symbol_id for c in grouped["related_components"]]
    test_ids = [t.symbol_id for t in grouped["related_tests"]]
    assert "sym-pay" in comp_ids
    assert "sym-test-pay" in test_ids
    assert "sym-modified" not in comp_ids
    assert "sym-auth" not in comp_ids
