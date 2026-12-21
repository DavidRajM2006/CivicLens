"""Replaceable text-similarity providers.

To add one, implement `EmbeddingProvider` and register it in `_PROVIDERS`.
"""
from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol

import numpy as np

from app.core.config import get_settings


class EmbeddingProvider(Protocol):
    name: str
    # Raw cosine at or below `floor` scores 0 and at or above `ceiling` scores 1, because
    # providers spread their similarities over very different ranges.
    floor: float
    ceiling: float

    def embed(self, texts: Sequence[str], corpus: Sequence[str]) -> np.ndarray:
        """Return one L2-normalised row per text. `corpus` is background text for term weighting."""


class TfidfProvider:
    """Deterministic baseline: word and character n-gram TF-IDF. Needs no model or network.

    It measures shared wording, not meaning: "drain blocked" and "sewer clogged" look unrelated.
    """

    name = "tfidf"
    floor = 0.03
    ceiling = 0.50

    def embed(self, texts, corpus):
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.pipeline import FeatureUnion
        from sklearn.preprocessing import normalize

        vectorizer = FeatureUnion([
            ("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english")),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)),
        ])
        try:
            # Sorted so the result does not depend on database row order.
            vectorizer.fit(sorted({*corpus, *texts}))
        except ValueError:  # nothing but stop words or punctuation
            return np.zeros((len(texts), 1))
        return normalize(vectorizer.transform(texts)).toarray()


class FastEmbedProvider:
    """Optional local sentence-embedding model. Downloads model files on first use."""

    floor = 0.20
    ceiling = 0.80

    def __init__(self) -> None:
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:
            raise RuntimeError(
                "EMBEDDING_PROVIDER=fastembed needs requirements-embeddings.txt installed") from exc
        model = get_settings().embedding_model
        self.name = f"fastembed:{model}"[:80]
        self._model = TextEmbedding(model)

    def embed(self, texts, corpus):
        vectors = np.array(list(self._model.embed(list(texts))))
        return vectors / np.clip(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12, None)


_PROVIDERS = {"tfidf": TfidfProvider, "fastembed": FastEmbedProvider}


@lru_cache
def get_provider(name: str | None = None) -> EmbeddingProvider:
    name = name or get_settings().embedding_provider
    if name not in _PROVIDERS:
        raise RuntimeError(f"Unknown EMBEDDING_PROVIDER {name!r}; choose from {sorted(_PROVIDERS)}")
    return _PROVIDERS[name]()


def similarities(provider: EmbeddingProvider, query: str, others: Sequence[str],
                 corpus: Sequence[str] = ()) -> list[float]:
    """Similarity of `query` to each other text, rescaled to 0..1."""
    if not others:
        return []
    vectors = provider.embed([query, *others], corpus)
    raw = vectors[1:] @ vectors[0]
    scaled = (raw - provider.floor) / (provider.ceiling - provider.floor)
    return [float(v) for v in np.clip(scaled, 0, 1)]
