"""Orchestration: ingest the KB once, then summarize offenses.

Wires the linear pipeline (SPEC §6): build_query -> retrieve -> build_prompt ->
llm.summarize -> validate (one bounded retry) -> attach provenance. All side
effects (network, fs) live behind the injected ``embedder`` / ``llm`` seams, so
the orchestration itself is unit-testable with fakes and no network.
"""

from __future__ import annotations

from pydantic import ValidationError

from .config import Settings
from .ingest.chunker import chunk_documents
from .ingest.embedder import Embedder, get_embedder
from .ingest.loader import load_kb
from .ingest.store import VectorStore
from .llm import LLMClient, get_llm
from .models import CoreResult, Offense, RetrievedContext, TriageResult
from .prompt import build_prompt
from .retrieval import build_query, retrieve

_RETRY_CORRECTION = (
    "Your previous response did not conform to the required schema. Respond again "
    "by calling submit_triage with all five fields: classification must be exactly "
    "'TP' or 'FP'; confidence must be exactly 'High', 'Medium', or 'Low'."
)


class TriageService:
    """Holds the in-memory vector store (built once) and runs triage."""

    def __init__(
        self,
        settings: Settings,
        embedder: Embedder | None = None,
        llm: LLMClient | None = None,
    ) -> None:
        self.settings = settings
        self.embedder = embedder if embedder is not None else get_embedder(settings)
        self.llm = llm if llm is not None else get_llm(settings)
        self.store = self._ingest()

    def _ingest(self) -> VectorStore:
        docs = load_kb(
            self.settings.kb_dir, exclude={self.settings.offense_filename}
        )
        if not docs:
            raise RuntimeError(
                f"no knowledge-base documents found in {self.settings.kb_dir} "
                "(KB_DIR); cannot build the vector store"
            )
        chunks = chunk_documents(
            docs, self.settings.chunk_size, self.settings.chunk_overlap
        )
        if not chunks:
            raise RuntimeError("knowledge base produced no chunks to embed")
        vectors = self.embedder.embed([c.text for c in chunks])
        store = VectorStore()
        store.add(chunks, vectors)
        return store

    def summarize(self, offense: Offense) -> TriageResult:
        """Run the full pipeline for one offense and return a validated result."""
        query = build_query(offense)
        chunks = retrieve(query, self.store, self.embedder, self.settings.retrieval_k)
        system, user = build_prompt(offense, chunks)
        core = self._summarize_with_retry(system, user)
        context = [
            RetrievedContext(source=c.source, score=c.score) for c in chunks
        ]
        return TriageResult.from_core(core, context)

    def _summarize_with_retry(self, system: str, user: str) -> CoreResult:
        """Call the LLM and validate; one bounded retry, then fail loudly."""
        last_error: ValidationError | None = None
        prompt = user
        for attempt in range(2):  # initial try + one retry
            raw = self.llm.summarize(system, prompt)
            try:
                return CoreResult.model_validate(raw)
            except ValidationError as exc:
                last_error = exc
                prompt = f"{user}\n\n{_RETRY_CORRECTION}"
        raise RuntimeError(
            f"LLM output failed schema validation after one retry: {last_error}"
        )
