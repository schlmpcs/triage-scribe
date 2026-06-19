"""In-memory vector store: cosine similarity over a small set of chunks.

No DB, no persisted index, no pre-baked vectors — built fresh each process
start from the embedded KB chunks (SPEC §3, §7.1).
"""

from __future__ import annotations

import numpy as np

from ..models import Chunk, RetrievedChunk


def _normalize(matrix: np.ndarray) -> np.ndarray:
    """L2-normalize each row; rows with zero norm are left as zeros."""
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


class VectorStore:
    """Holds chunk text + metadata alongside their (normalized) vectors."""

    def __init__(self) -> None:
        self._chunks: list[Chunk] = []
        self._matrix: np.ndarray | None = None

    def __len__(self) -> int:
        return len(self._chunks)

    def add(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        """Add chunks with their embedding vectors."""
        if len(chunks) != len(vectors):
            raise ValueError(
                f"chunks ({len(chunks)}) and vectors ({len(vectors)}) length mismatch"
            )
        if not chunks:
            return
        normalized = _normalize(np.asarray(vectors, dtype=np.float32))
        self._chunks.extend(chunks)
        self._matrix = (
            normalized
            if self._matrix is None
            else np.vstack([self._matrix, normalized])
        )

    def search(self, query_vector: list[float], k: int) -> list[RetrievedChunk]:
        """Return the top-``k`` chunks by cosine similarity to ``query_vector``."""
        if self._matrix is None or not self._chunks or k <= 0:
            return []
        query = _normalize(np.asarray([query_vector], dtype=np.float32))[0]
        sims = self._matrix @ query
        k = min(k, len(self._chunks))
        top_idx = np.argsort(-sims)[:k]
        return [
            RetrievedChunk(
                text=self._chunks[i].text,
                source=self._chunks[i].source,
                score=float(sims[i]),
            )
            for i in top_idx
        ]
