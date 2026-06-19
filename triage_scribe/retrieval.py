"""Retrieval stage: build a KB query from an offense and fetch ranked chunks.

The query builder surfaces the signals the SOC knowledge base is organized
around (rule, source IP + rDNS, ports, usernames, target host/network) and —
critically — the decision signal: a *successful* authentication during a
brute-force burst is what separates a true positive from a false positive, so
when present it is named explicitly in the query (SPEC §7.3, decision signal).

This module is pure orchestration over the :class:`Embedder` / :class:`VectorStore`
seams; it does no network or filesystem work itself.
"""

from __future__ import annotations

import re

from .ingest.embedder import Embedder
from .ingest.store import VectorStore
from .models import Offense, RetrievedChunk

SUCCESS_PHRASE = "successful authentication"


def _unique(values: list[str | None]) -> list[str]:
    """Drop falsy values and duplicates while preserving order."""
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            out.append(value)
    return out


def build_query(offense: Offense) -> str:
    """Compose a compact natural-language retrieval query for ``offense``.

    Emphasizes rule/description, source IP + rDNS (the Tor hint), destination
    ports, targeted usernames, and the target host/network. If the offense
    contains a successful authentication event, the exact phrase
    ``"successful authentication"`` and the successful username(s) are included;
    otherwise the phrase is omitted entirely.
    """
    parts: list[str] = []

    if offense.description:
        parts.append(offense.description)

    source = offense.offenseSource or offense.attacker
    if source:
        parts.append(f"source IP {source}")
    if offense.attackerDescription:
        parts.append(offense.attackerDescription)

    ports = _unique(
        [str(e.destinationport) for e in offense.top_events if e.destinationport]
    )
    if ports:
        parts.append("destination port " + ", ".join(ports))

    usernames = _unique([e.username for e in offense.top_events])
    if usernames:
        parts.append("targeted usernames " + ", ".join(usernames))

    target = offense.target or offense.targetDescription
    if target:
        parts.append(f"target host {target}")
    if offense.targetNetwork:
        parts.append(f"target network {offense.targetNetwork}")

    success_events = offense.successful_auth_events()
    if success_events:
        success_users = _unique([e.username for e in success_events])
        clause = SUCCESS_PHRASE
        if success_users:
            clause += " by " + ", ".join(success_users)
        parts.append(clause)

    return ". ".join(parts)


def _normalized_text(text: str) -> str:
    """Collapse whitespace and case for near-identical duplicate detection."""
    return re.sub(r"\s+", " ", text).strip().lower()


def retrieve(
    query: str, store: VectorStore, embedder: Embedder, k: int
) -> list[RetrievedChunk]:
    """Embed ``query`` and return the top ``k`` deduped chunks by score.

    Over-fetches a little to absorb dedupe loss, drops chunks whose normalized
    text repeats (keeping the higher-scoring / first occurrence), and returns at
    most ``k`` chunks sorted by descending score.
    """
    if k <= 0:
        return []

    vec = embedder.embed([query])[0]
    k_padded = k * 2 + 4
    candidates = store.search(vec, k_padded)
    candidates.sort(key=lambda c: c.score, reverse=True)

    deduped: list[RetrievedChunk] = []
    seen: set[str] = set()
    for chunk in candidates:
        key = _normalized_text(chunk.text)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(chunk)
        if len(deduped) == k:
            break

    return deduped
