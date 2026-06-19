"""Embedding backends behind a thin provider-agnostic interface.

Default backend is hosted OpenAI ``text-embedding-3-small`` (multilingual — the
KB is in Russian while the query is English, so cross-lingual retrieval
matters). A deterministic, dependency-free ``hash`` backend keeps unit/
integration tests fully offline and serves as an explicit no-key fallback.

Provider SDKs are imported lazily inside the backend constructors so importing
this module never requires a network/SDK and never reads a key implicitly.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol, runtime_checkable

from ..config import Settings


@runtime_checkable
class Embedder(Protocol):
    """Turns text into vectors. The seam a mock/fake replaces in tests."""

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def _tokenize(text: str) -> list[str]:
    return [t for t in re.split(r"\W+", text.lower()) if t]


class HashEmbedder:
    """Deterministic lexical embedder: bag of hashed tokens, L2-normalized.

    Offline, reproducible, no dependencies. Not semantic — retrieval quality is
    well below a hosted model — but sufficient for deterministic tests and as a
    transparent no-key fallback.
    """

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in _tokenize(text):
            digest = hashlib.md5(tok.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:8], "big") % self.dim
            vec[bucket] += 1.0
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            return vec
        return [v / norm for v in vec]


class OpenAIEmbedder:
    """Hosted embeddings via the OpenAI API (e.g. text-embedding-3-small)."""

    def __init__(self, model: str, api_key: str) -> None:
        from openai import OpenAI  # lazy import: only when this backend is used

        self._client = OpenAI(api_key=api_key)
        self._model = model

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = self._client.embeddings.create(model=self._model, input=texts)
        return [item.embedding for item in response.data]


def get_embedder(settings: Settings) -> Embedder:
    """Construct the embedder selected by ``settings.embedding_backend``.

    Fails loudly when the hosted backend is selected without a key — no silent
    fallback that would degrade retrieval without the operator knowing.
    """
    backend = settings.embedding_backend.lower()
    if backend == "hash":
        return HashEmbedder()
    if backend == "openai":
        if not settings.openai_api_key:
            raise RuntimeError(
                "EMBEDDING_BACKEND=openai requires OPENAI_API_KEY. "
                "Set OPENAI_API_KEY, or use EMBEDDING_BACKEND=hash for the "
                "offline deterministic embedder."
            )
        return OpenAIEmbedder(settings.embedding_model, settings.openai_api_key)
    raise ValueError(
        f"Unknown EMBEDDING_BACKEND {settings.embedding_backend!r} "
        "(expected 'openai' or 'hash')"
    )
