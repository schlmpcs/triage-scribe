"""Tests for the KB chunker (heading splits + overlap windowing)."""

from __future__ import annotations

import re

from triage_scribe.ingest.chunker import chunk_documents
from triage_scribe.models import Chunk, Document


def _words(text: str) -> set[str]:
    return {w for w in re.split(r"\W+", text.lower()) if w}


def test_markdown_headings_keep_sections_intact() -> None:
    doc = Document(
        source="play.md",
        doc_type="md",
        text="# A\nalpha body\n## B\nbeta body",
    )
    chunks = chunk_documents([doc], chunk_size=800, overlap=120)

    assert len(chunks) >= 2
    section_a = next(c for c in chunks if "alpha body" in c.text)
    assert "beta body" not in section_a.text


def test_long_section_splits_with_overlap() -> None:
    body = " ".join(f"word{i:03d}" for i in range(200))
    doc = Document(source="long.md", doc_type="md", text=f"# Big\n{body}")

    chunks = chunk_documents([doc], chunk_size=200, overlap=50)

    assert len(chunks) > 1
    for first, second in zip(chunks, chunks[1:]):
        shared = _words(first.text) & _words(second.text)
        assert shared, f"expected overlapping words between {first.text!r} and {second.text!r}"


def test_long_paragraph_txt_splits_with_overlap() -> None:
    body = " ".join(f"token{i:03d}" for i in range(200))
    doc = Document(source="notes.txt", doc_type="txt", text=body)

    chunks = chunk_documents([doc], chunk_size=200, overlap=50)

    assert len(chunks) > 1
    assert all(len(c.text) <= 220 for c in chunks)
    first, second = chunks[0], chunks[1]
    assert _words(first.text) & _words(second.text)


def test_txt_packs_paragraphs_and_splits_on_blank_lines() -> None:
    doc = Document(
        source="notes.txt",
        doc_type="txt",
        text="para one alpha\n\npara two beta\n\npara three gamma",
    )

    chunks = chunk_documents([doc], chunk_size=20, overlap=5)

    joined = " ".join(c.text for c in chunks)
    assert "alpha" in joined and "beta" in joined and "gamma" in joined
    assert len(chunks) >= 2


def test_metadata_is_propagated() -> None:
    doc = Document(source="play.md", doc_type="md", text="# T\nbody text")
    chunks = chunk_documents([doc], chunk_size=800, overlap=120)

    assert chunks
    for chunk in chunks:
        assert isinstance(chunk, Chunk)
        assert chunk.source == "play.md"
        assert chunk.doc_type == "md"


def test_empty_and_whitespace_documents_yield_no_chunks() -> None:
    docs = [
        Document(source="empty.md", doc_type="md", text=""),
        Document(source="blank.txt", doc_type="txt", text="   \n\n  \t  \n"),
    ]
    assert chunk_documents(docs, chunk_size=800, overlap=120) == []


def test_overlap_clamped_when_not_less_than_chunk_size() -> None:
    body = " ".join(f"w{i:03d}" for i in range(100))
    doc = Document(source="x.txt", doc_type="txt", text=body)

    chunks = chunk_documents([doc], chunk_size=50, overlap=80)

    assert len(chunks) > 1
    assert all(c.text.strip() for c in chunks)


def test_order_is_preserved_across_documents() -> None:
    docs = [
        Document(source="first.md", doc_type="md", text="# One\nfirst doc"),
        Document(source="second.md", doc_type="md", text="# Two\nsecond doc"),
    ]
    chunks = chunk_documents(docs, chunk_size=800, overlap=120)

    sources = [c.source for c in chunks]
    assert sources.index("first.md") < sources.index("second.md")
