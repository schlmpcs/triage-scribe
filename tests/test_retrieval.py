"""Tests for the retrieval stage: query construction + ranked KB lookup."""

from __future__ import annotations

from triage_scribe.ingest.embedder import HashEmbedder
from triage_scribe.ingest.store import VectorStore
from triage_scribe.models import Chunk, Offense, RetrievedChunk, TopEvent
from triage_scribe.retrieval import build_query, retrieve


def _offense_with_success() -> Offense:
    return Offense(
        description="Multiple Login Failures followed by Success",
        offenseSource="185.220.101.47",
        attacker="185.220.101.47",
        attackerDescription="tor-exit-node-de.example.net (Tor exit node)",
        target="auth-prod-01",
        targetNetwork="PROD_SERVERS",
        top_events=[
            TopEvent(
                username="deploy-svc",
                destinationport=22,
                event_outcome="failure",
            ),
            TopEvent(
                username="deploy-svc",
                destinationport=22,
                event_outcome="success",
            ),
        ],
    )


def _offense_failures_only() -> Offense:
    return Offense(
        description="Multiple Login Failures",
        offenseSource="185.220.101.47",
        attackerDescription="tor-exit-node-de.example.net (Tor exit node)",
        target="auth-prod-01",
        targetNetwork="PROD_SERVERS",
        top_events=[
            TopEvent(username="root", destinationport=22, event_outcome="failure"),
            TopEvent(username="admin", destinationport=22, event_outcome="failure"),
        ],
    )


def test_build_query_surfaces_success_signal_and_facts() -> None:
    query = build_query(_offense_with_success()).lower()

    assert "successful authentication" in query
    assert "deploy-svc" in query
    assert "185.220.101.47" in query
    assert "22" in query
    assert "tor" in query
    assert "prod_servers" in query


def test_build_query_omits_success_phrase_for_failures_only() -> None:
    query = build_query(_offense_failures_only()).lower()

    assert "successful authentication" not in query
    # the rest of the signals are still surfaced
    assert "185.220.101.47" in query
    assert "tor" in query
    assert "22" in query


def test_build_query_tolerates_missing_fields() -> None:
    offense = Offense(top_events=[TopEvent(username="svc", event_outcome="failure")])

    query = build_query(offense)

    assert isinstance(query, str)
    assert "successful authentication" not in query.lower()
    assert "svc" in query


def _build_store() -> VectorStore:
    embedder = HashEmbedder()
    chunks = [
        Chunk(
            text="Tor exit node brute force against production auth server.",
            source="playbook_bruteforce.md",
            doc_type="playbook",
        ),
        Chunk(
            text="Successful authentication from a Tor exit node is an escalation trigger.",
            source="playbook_escalation.md",
            doc_type="playbook",
        ),
        # exact duplicate text of the chunk above (different source/whitespace/case)
        Chunk(
            text="  successful AUTHENTICATION from a Tor exit node is an escalation trigger.  ",
            source="playbook_escalation_copy.md",
            doc_type="playbook",
        ),
        Chunk(
            text="Routine password rotation policy for service accounts.",
            source="policy_rotation.md",
            doc_type="policy",
        ),
        Chunk(
            text="Patch management cadence for Linux servers.",
            source="policy_patching.md",
            doc_type="policy",
        ),
    ]
    vectors = embedder.embed([c.text for c in chunks])
    store = VectorStore()
    store.add(chunks, vectors)
    return store


def test_retrieve_returns_ranked_deduped_chunks() -> None:
    store = _build_store()
    embedder = HashEmbedder()
    query = build_query(_offense_with_success())

    k = 3
    results = retrieve(query, store, embedder, k)

    assert len(results) <= k
    assert all(isinstance(r, RetrievedChunk) for r in results)

    # scores strictly non-increasing (descending order)
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)

    # no two results share the same normalized text
    normalized = [" ".join(r.text.split()).lower() for r in results]
    assert len(normalized) == len(set(normalized))


def test_retrieve_k_zero_returns_empty() -> None:
    store = _build_store()
    embedder = HashEmbedder()

    assert retrieve("anything", store, embedder, 0) == []
