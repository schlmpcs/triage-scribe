"""Load the SOC knowledge base from files into typed :class:`Document` objects.

Reads the regular files directly inside ``kb_dir`` (non-recursive), skipping
dotfiles and any explicitly excluded names (e.g. the offense fixture). No facts
are hardcoded — the KB content always comes from disk (SPEC §3, §7.1).
"""

from __future__ import annotations

from pathlib import Path

from ..models import Document


def _doc_type(name: str) -> str:
    """Return the file extension (lowercased, no dot); ``"txt"`` if none."""
    suffix = Path(name).suffix
    return suffix[1:].lower() if suffix else "txt"


def load_kb(kb_dir: Path, exclude: set[str] | None = None) -> list[Document]:
    """Load KB files from ``kb_dir`` into documents, sorted by source.

    Reads only regular files directly inside ``kb_dir`` (non-recursive),
    skipping dotfiles and any file whose name is in ``exclude``.
    """
    if not kb_dir.exists():
        raise FileNotFoundError(f"KB directory does not exist: {kb_dir}")
    if not kb_dir.is_dir():
        raise NotADirectoryError(f"KB path is not a directory: {kb_dir}")

    excluded = exclude or set()
    documents: list[Document] = []
    for entry in kb_dir.iterdir():
        if not entry.is_file():
            continue
        if entry.name.startswith("."):
            continue
        if entry.name in excluded:
            continue
        documents.append(
            Document(
                source=entry.name,
                doc_type=_doc_type(entry.name),
                text=entry.read_text(encoding="utf-8"),
            )
        )

    documents.sort(key=lambda doc: doc.source)
    return documents
