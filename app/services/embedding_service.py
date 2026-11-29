"""Embedding service: explicit semantic embedding generation with Sentence Transformers."""

import hashlib
import logging
import os
import re
from abc import ABC, abstractmethod
from typing import List

import numpy as np

from app.config import settings

logger = logging.getLogger(__name__)


class EmbeddingModelUnavailableError(RuntimeError):
    """Raised when the configured semantic embedding model cannot be loaded."""


class BaseEmbeddingProvider(ABC):
    """Abstract base class for vector embedding models."""

    @abstractmethod
    def embed_text(self, text: str) -> List[float]:
        """Generate a normalized embedding vector for a single string."""
        pass

    def embed_query(self, text: str) -> List[float]:
        """Convenience alias for embed_text."""
        return self.embed_text(text)

    @abstractmethod
    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Generate normalized embedding vectors for a list of strings."""
        pass

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Return the dimensionality of the generated vectors."""
        pass

    @property
    def model_identifier(self) -> str:
        """Return an explicit identifier for the embedding model."""
        return self.__class__.__name__


class LocalFeatureEmbeddingProvider(BaseEmbeddingProvider):
    """Deterministic, lightweight local feature-hashing baseline provider.

    Used only when explicitly requested (e.g. offline baseline benchmarks).
    Never silently substituted for semantic embeddings.
    """

    def __init__(self, dimension: int = 128):
        self._dim = dimension

    @property
    def dimension(self) -> int:
        return self._dim

    @property
    def model_identifier(self) -> str:
        return f"local-feature-hash-{self._dim}"

    @staticmethod
    def _extract_features(text: str) -> List[str]:
        s1 = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
        clean = s1.lower().replace("_", " ").replace(".", " ").replace(":", " ")
        words = [w for w in re.split(r"\s+", clean) if w]

        features: List[str] = []
        for w in words:
            features.append(w)
            if len(w) >= 3:
                for n in (3, 4):
                    for i in range(len(w) - n + 1):
                        features.append(w[i : i + n])
        return features

    def embed_text(self, text: str) -> List[float]:
        if not text or not text.strip():
            return [0.0] * self._dim

        features = self._extract_features(text)
        if not features:
            return [0.0] * self._dim

        vec = np.zeros(self._dim, dtype=np.float32)
        for feat in features:
            h = int.from_bytes(hashlib.md5(feat.encode("utf-8")).digest()[:4], "little")
            bucket = h % self._dim
            sign = 1.0 if (h >> 16) & 1 else -1.0
            vec[bucket] += sign

        norm = float(np.linalg.norm(vec))
        if norm > 1e-9:
            vec = vec / norm

        return vec.tolist()

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return [self.embed_text(t) for t in texts]


class SentenceTransformerEmbeddingProvider(BaseEmbeddingProvider):
    """Semantic embedding provider backed by Sentence Transformers (default: all-MiniLM-L6-v2)."""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2"):
        self.model_name = model_name
        self._model = None
        self._dim = 384

    def _load_model(self):
        if self._model is None:
            try:
                os.environ.setdefault("HF_HUB_OFFLINE", "1")
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name)
                self._dim = int(self._model.get_sentence_embedding_dimension())
            except Exception as exc:
                raise EmbeddingModelUnavailableError(
                    f"Semantic embedding model '{self.model_name}' is unavailable: {exc}"
                ) from exc

    @property
    def dimension(self) -> int:
        return self._dim

    @property
    def model_identifier(self) -> str:
        return self.model_name

    def embed_text(self, text: str) -> List[float]:
        self._load_model()
        vec = self._model.encode(text, normalize_embeddings=True)
        return vec.tolist()

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        self._load_model()
        vecs = self._model.encode(texts, normalize_embeddings=True)
        return [v.tolist() for v in vecs]


def get_embedding_provider(
    provider_name: str | None = None,
    model_name: str | None = None,
) -> BaseEmbeddingProvider:
    """Return the explicitly configured embedding provider.

    Defaults to SentenceTransformerEmbeddingProvider('all-MiniLM-L6-v2').
    Never silently falls back to character-hash embeddings.
    """
    selected = (provider_name or settings.EMBEDDING_PROVIDER).strip().lower()
    target_model = (model_name or settings.EMBEDDING_MODEL_NAME).strip()

    if selected == "local_feature":
        return LocalFeatureEmbeddingProvider(dimension=128)
    if selected == "sentence_transformer":
        return SentenceTransformerEmbeddingProvider(model_name=target_model)

    raise EmbeddingModelUnavailableError(
        f"Unsupported embedding provider '{selected}'. Expected 'sentence_transformer' or 'local_feature'."
    )
