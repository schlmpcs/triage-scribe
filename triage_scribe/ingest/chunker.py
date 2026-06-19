"""Split KB documents into retrieval chunks (SPEC §7.1).

Chunking is character-based. Markdown documents are split structurally at
heading lines so a small playbook section stays intact as one chunk; only
oversized sections are further windowed. Other text is packed paragraph by
paragraph. Oversized units fall back to overlapping word-boundary windows so
neighbouring chunks share context across the cut.
"""

from __future__ import annotations

from ..models import Chunk, Document


def chunk_documents(
    docs: list[Document], chunk_size: int, overlap: int
) -> list[Chunk]:
    """Chunk every document, preserving order and carrying source metadata."""
    overlap = _clamp_overlap(chunk_size, overlap)
    chunks: list[Chunk] = []
    for doc in docs:
        if doc.doc_type == "md":
            texts = _chunk_markdown(doc.text, chunk_size, overlap)
        else:
            texts = _chunk_paragraphs(doc.text, chunk_size, overlap)
        for text in texts:
            if text.strip():
                chunks.append(
                    Chunk(text=text, source=doc.source, doc_type=doc.doc_type)
                )
    return chunks


def _clamp_overlap(chunk_size: int, overlap: int) -> int:
    """Keep overlap strictly below chunk_size (and non-negative)."""
    if overlap < 0:
        return 0
    if overlap >= chunk_size:
        return max(chunk_size - 1, 0)
    return overlap


def _chunk_markdown(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Split markdown into heading-delimited sections, windowing oversized ones."""
    sections = _split_sections(text)
    chunks: list[str] = []
    for section in sections:
        if not section.strip():
            continue
        if len(section) <= chunk_size:
            chunks.append(section)
        else:
            chunks.extend(_window_text(section, chunk_size, overlap))
    return chunks


def _split_sections(text: str) -> list[str]:
    """Group lines into sections starting at each heading line ('#' prefix)."""
    sections: list[str] = []
    current: list[str] = []
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("#"):
            if current:
                sections.append("".join(current))
                current = []
        current.append(line)
    if current:
        sections.append("".join(current))
    return sections


def _chunk_paragraphs(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Pack blank-line paragraphs up to chunk_size, windowing oversized ones."""
    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    buffer = ""
    for para in paragraphs:
        if len(para) > chunk_size:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            chunks.extend(_window_text(para, chunk_size, overlap))
            continue
        candidate = f"{buffer}\n\n{para}" if buffer else para
        if len(candidate) <= chunk_size:
            buffer = candidate
        else:
            if buffer:
                chunks.append(buffer)
            buffer = para
    if buffer:
        chunks.append(buffer)
    return chunks


def _window_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Slide a ~chunk_size window over text, snapping cuts to word boundaries.

    Consecutive windows share whole words so context is not severed mid-cut.
    """
    if len(text) <= chunk_size:
        return [text]
    step = max(chunk_size - overlap, 1)
    chunks: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + chunk_size, length)
        cut = _word_boundary(text, start, end, length)
        chunks.append(text[start:cut])
        if cut >= length:
            break
        next_start = _word_start(text, start + step)
        if next_start <= start:
            next_start = start + step
        start = next_start
    return chunks


def _word_boundary(text: str, start: int, end: int, length: int) -> int:
    """Back up ``end`` to the last whitespace within the window, if any."""
    if end >= length:
        return length
    space = text.rfind(" ", start, end)
    if space == -1 or space <= start:
        return end
    return space


def _word_start(text: str, index: int) -> int:
    """Advance ``index`` forward to the next non-whitespace start of a word."""
    index = min(index, len(text))
    while index < len(text) and text[index].isspace():
        index += 1
    return index
