"""Embedding service: modular code embedding generation with fallback support."""

import hashlib
import logging
import re
from abc import ABC, abstractmethod
from typing import List

import numpy as np

logger = logging.getLogger(__name__)


class BaseEmbeddingProvider(ABC):
    """Abstract base class for vector embedding models."""

    @abstractmethod
    def embed_text(self, text: str) -> List[float]:
        """Generate a normalized embedding vector for a single string."""
        pass

    @abstractmethod
    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Generate normalized embedding vectors for a list of strings."""
        pass

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Return the dimensionality of the generated vectors."""
        pass


class LocalFeatureEmbeddingProvider(BaseEmbeddingProvider):
    """Deterministic, lightweight local vector embedding provider.

    Uses subword character n-grams (FastText style) and token hash projections.
    Captures morphological and semantic code similarities (snake_case, camelCase, stems)
    100% locally with NumPy without requiring external model downloads.
    """

    def __init__(self, dimension: int = 128):
        self._dim = dimension

    @property
    def dimension(self) -> int:
        return self._dim

    @staticmethod
    def _extract_features(text: str) -> List[str]:
        # Split on whitespace, underscores, and camelCase boundaries
        s1 = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
        clean = s1.lower().replace("_", " ").replace(".", " ").replace(":", " ")
        words = [w for w in re.split(r"\s+", clean) if w]

        features: List[str] = []
        for w in words:
            features.append(w)
            if len(w) >= 3:
                # 3-gram and 4-gram character features
                for n in (3, 4):
                    for i in range(len(w) - n + 1):
                        features.append(w[i : i + n])
        return features

    def _hash_feature(self, feature: str) -> np.ndarray:
        h = hashlib.sha256(feature.encode("utf-8")).digest()
        seed = int.from_bytes(h[:4], "little")
        rng = np.random.RandomState(seed)
        return rng.randn(self._dim)

    def embed_text(self, text: str) -> List[float]:
        if not text or not text.strip():
            return [0.0] * self._dim

        features = self._extract_features(text)
        if not features:
            return [0.0] * self._dim

        vec_sum = np.zeros(self._dim, dtype=np.float32)
        for feat in features:
            vec_sum += self._hash_feature(feat)

        norm = np.linalg.norm(vec_sum)
        if norm > 1e-9:
            vec_sum = vec_sum / norm

        return vec_sum.tolist()

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return [self.embed_text(t) for t in texts]


class SentenceTransformerEmbeddingProvider(BaseEmbeddingProvider):
    """Sentence Transformers provider (e.g. all-MiniLM-L6-v2)."""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2"):
        self.model_name = model_name
        self._model = None
        self._dim = 384

    def _load_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(self.model_name)
            self._dim = self._model.get_sentence_embedding_dimension()

    @property
    def dimension(self) -> int:
        return self._dim

    def embed_text(self, text: str) -> List[float]:
        self._load_model()
        vec = self._model.encode(text, normalize_embeddings=True)
        return vec.tolist()

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        self._load_model()
        vecs = self._model.encode(texts, normalize_embeddings=True)
        return vecs.tolist()


def get_embedding_provider() -> BaseEmbeddingProvider:
    """Factory: returns SentenceTransformer provider if installed, else LocalFeature provider."""
    try:
        import sentence_transformers  # noqa: F401
        logger.info("SentenceTransformer available; using all-MiniLM-L6-v2")
        return SentenceTransformerEmbeddingProvider()
    except Exception:
        logger.info("Using LocalFeatureEmbeddingProvider (offline subword n-gram)")
        return LocalFeatureEmbeddingProvider(dimension=128)
