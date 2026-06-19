"""Integration tests: the full pipeline with a stubbed LLM (offline, no key).

Exercises orchestration, retrieval wiring, schema validation, the bounded
retry, and the golden case (SPEC §9): the sample offense must yield
classification=TP, confidence=High. The LLM is mocked so the test is
deterministic; the real-model assertion lives in the key-gated live test.
"""

from __future__ import annotations

import json

import pytest

from triage_scribe.config import Settings
from triage_scribe.models import Offense
from triage_scribe.prompt import build_prompt
from triage_scribe.retrieval import build_query, retrieve
from triage_scribe.service import TriageService

GOLDEN = {
    "summary": (
        "External Tor exit node (185.220.101.47) brute-forced SSH against the "
        "critical production auth server auth-server-prod-01, with one successful "
        "authentication as deploy-svc."
    ),
    "classification": "TP",
    "classification_rationale": (
        "A successful authentication during a brute-force burst from a Tor exit "
        "node against a critical production asset matches the playbook's INCIDENT "
        "triggers."
    ),
    "recommended_action": (
        "Follow the SSH/RDP brute-force playbook; immediately review and contain "
        "the deploy-svc account (brute_force_playbook.md)."
    ),
    "confidence": "High",
}


class FixedLLM:
    """Returns a fixed payload; counts calls."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    def summarize(self, system: str, user: str) -> dict:
        self.calls += 1
        return dict(self.payload)


class FlakyLLM:
    """Invalid on the first call, valid afterwards — exercises the retry."""

    def __init__(self, bad: dict, good: dict) -> None:
        self.bad = bad
        self.good = good
        self.calls = 0

    def summarize(self, system: str, user: str) -> dict:
        self.calls += 1
        return dict(self.bad if self.calls == 1 else self.good)


def _service(llm) -> TriageService:
    settings = Settings(
        embedding_backend="hash", anthropic_api_key="test", kb_dir="kb"
    )
    return TriageService(settings, llm=llm)


def _offense() -> Offense:
    with open("kb/Offense", encoding="utf-8") as fh:
        return Offense.model_validate(json.load(fh))


def test_full_pipeline_mocked_llm() -> None:
    result = _service(FixedLLM(GOLDEN)).summarize(_offense())
    assert result.classification == "TP"
    assert result.confidence == "High"
    assert result.retrieved_context  # provenance attached
    assert all(c.source and isinstance(c.score, float) for c in result.retrieved_context)


def test_golden_case_tp_high() -> None:
    """Regression gate (SPEC §9)."""
    result = _service(FixedLLM(GOLDEN)).summarize(_offense())
    assert (result.classification, result.confidence) == ("TP", "High")


def test_retrieval_surfaces_brute_force_playbook() -> None:
    result = _service(FixedLLM(GOLDEN)).summarize(_offense())
    sources = [c.source for c in result.retrieved_context]
    assert "brute_force_playbook.md" in sources


def test_prompt_surfaces_decision_signal() -> None:
    """The assembled prompt must carry the successful-auth signal (FP vs TP)."""
    svc = _service(FixedLLM(GOLDEN))
    offense = _offense()
    chunks = retrieve(build_query(offense), svc.store, svc.embedder, 4)
    _system, user = build_prompt(offense, chunks)
    assert "success" in user.lower()
    assert "deploy-svc" in user


def test_bounded_retry_recovers_from_invalid() -> None:
    bad = {**GOLDEN, "classification": "MAYBE"}
    llm = FlakyLLM(bad, GOLDEN)
    result = _service(llm).summarize(_offense())
    assert result.classification == "TP"
    assert llm.calls == 2  # retried exactly once


def test_persistent_invalid_output_fails_loudly() -> None:
    bad = {**GOLDEN, "confidence": "Very High"}
    llm = FixedLLM(bad)
    with pytest.raises(RuntimeError):
        _service(llm).summarize(_offense())
    assert llm.calls == 2  # initial try + one retry, then raise
