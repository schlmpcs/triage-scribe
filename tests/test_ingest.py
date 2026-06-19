"""Offline tests for the hash embedder, embedder factory, and vector store."""

from __future__ import annotations

import math

import pytest

from triage_scribe.config import Settings
from triage_scribe.ingest.embedder import HashEmbedder, get_embedder
from triage_scribe.ingest.store import VectorStore
from triage_scribe.models import Chunk


def _chunk(text: str, source: str = "kb/doc.md") -> Chunk:
    return Chunk(text=text, source=source, doc_type="playbook")


# --------------------------------------------------------------------------- #
# HashEmbedder
# --------------------------------------------------------------------------- #
def test_hash_embedder_deterministic() -> None:
    embedder = HashEmbedder()
    text = "successful authentication from a tor exit node"
    [first], [second] = embedder.embed([text]), embedder.embed([text])
    assert first == second


def test_hash_embedder_dim_is_512() -> None:
    [vec] = HashEmbedder().embed(["brute force burst against auth server"])
    assert len(vec) == 512


def test_hash_embedder_is_l2_normalized() -> None:
    [vec] = HashEmbedder().embed(["critical production auth server"])
    norm = math.sqrt(sum(v * v for v in vec))
    assert norm == pytest.approx(1.0)


def test_hash_embedder_empty_input() -> None:
    assert HashEmbedder().embed([]) == []


# --------------------------------------------------------------------------- #
# get_embedder factory
# --------------------------------------------------------------------------- #
def test_get_embedder_hash_backend() -> None:
    embedder = get_embedder(Settings(embedding_backend="hash"))
    assert isinstance(embedder, HashEmbedder)


def test_get_embedder_openai_without_key_raises_runtime_error() -> None:
    with pytest.raises(RuntimeError):
        get_embedder(Settings(embedding_backend="openai", openai_api_key=None))


def test_get_embedder_unknown_backend_raises_value_error() -> None:
    with pytest.raises(ValueError):
        get_embedder(Settings(embedding_backend="bogus"))


# --------------------------------------------------------------------------- #
# VectorStore
# --------------------------------------------------------------------------- #
def test_vector_store_len_after_add() -> None:
    embedder = HashEmbedder()
    chunks = [_chunk("alpha one"), _chunk("beta two"), _chunk("gamma three")]
    vectors = embedder.embed([c.text for c in chunks])
    store = VectorStore()
    store.add(chunks, vectors)
    assert len(store) == 3


def test_vector_store_search_returns_self_first_with_score_one() -> None:
    embedder = HashEmbedder()
    chunks = [
        _chunk("brute force from tor exit node", source="kb/a.md"),
        _chunk("scheduled backup job completed", source="kb/b.md"),
        _chunk("dns query to internal resolver", source="kb/c.md"),
    ]
    vectors = embedder.embed([c.text for c in chunks])
    store = VectorStore()
    store.add(chunks, vectors)

    target_idx = 0
    results = store.search(vectors[target_idx], k=3)
    assert len(results) == 3
    assert results[0].source == chunks[target_idx].source
    assert results[0].score == pytest.approx(1.0)


def test_vector_store_search_respects_top_k_ordering() -> None:
    embedder = HashEmbedder()
    chunks = [_chunk("alpha one"), _chunk("beta two"), _chunk("gamma three")]
    vectors = embedder.embed([c.text for c in chunks])
    store = VectorStore()
    store.add(chunks, vectors)

    results = store.search(vectors[1], k=2)
    assert len(results) == 2
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)
    assert results[0].source == chunks[1].source


def test_vector_store_add_length_mismatch_raises() -> None:
    embedder = HashEmbedder()
    chunks = [_chunk("alpha"), _chunk("beta")]
    vectors = embedder.embed(["alpha"])  # only one vector for two chunks
    store = VectorStore()
    with pytest.raises(ValueError):
        store.add(chunks, vectors)


def test_vector_store_search_on_empty_store() -> None:
    [query] = HashEmbedder().embed(["anything"])
    assert VectorStore().search(query, k=4) == []
