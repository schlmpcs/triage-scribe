"""Tests for the shared offense/result contracts in ``triage_scribe.models``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from triage_scribe.models import (
    LLM_OUTPUT_SCHEMA,
    CoreResult,
    Offense,
    RetrievedContext,
    TriageResult,
)

SAMPLE_OFFENSE_PATH = Path(__file__).resolve().parents[1] / "kb" / "Offense"


def _load_sample() -> dict:
    with open(SAMPLE_OFFENSE_PATH) as fh:
        return json.load(fh)


def _valid_core_dict() -> dict:
    return {
        "summary": "Brute-force burst from a Tor exit node with one success.",
        "classification": "TP",
        "classification_rationale": "Successful auth amid failures.",
        "recommended_action": "Escalate per brute-force playbook.",
        "confidence": "High",
    }


# --------------------------------------------------------------------------- #
# Offense parsing
# --------------------------------------------------------------------------- #
def test_full_sample_offense_parses_and_populates_top_events() -> None:
    offense = Offense.model_validate(_load_sample())
    assert len(offense.top_events) == 3
    assert offense.description == "RUL_0041200_common:Brute_Force_Auth_Multiple_Targets"


def test_successful_auth_events_returns_only_deploy_svc() -> None:
    offense = Offense.model_validate(_load_sample())
    successes = offense.successful_auth_events()
    assert len(successes) == 1
    assert successes[0].username == "deploy-svc"
    assert successes[0].event_outcome == "success"


def test_partial_offense_parses_with_empty_events_and_none_optionals() -> None:
    offense = Offense.model_validate({"description": "x"})
    assert offense.description == "x"
    assert offense.top_events == []
    assert offense.attacker is None
    assert offense.target is None
    assert offense.id is None


def test_empty_object_raises() -> None:
    with pytest.raises(ValidationError):
        Offense.model_validate({})


def test_offense_ignores_unknown_extra_field() -> None:
    offense = Offense.model_validate({"description": "x", "totally_unknown": 123})
    assert offense.description == "x"
    assert not hasattr(offense, "totally_unknown")


# --------------------------------------------------------------------------- #
# CoreResult validation
# --------------------------------------------------------------------------- #
def test_valid_core_result_validates() -> None:
    core = CoreResult.model_validate(_valid_core_dict())
    assert core.classification == "TP"
    assert core.confidence == "High"


def test_invalid_classification_raises() -> None:
    data = _valid_core_dict()
    data["classification"] = "MAYBE"
    with pytest.raises(ValidationError):
        CoreResult.model_validate(data)


def test_invalid_confidence_raises() -> None:
    data = _valid_core_dict()
    data["confidence"] = "Very High"
    with pytest.raises(ValidationError):
        CoreResult.model_validate(data)


def test_missing_required_field_raises() -> None:
    data = _valid_core_dict()
    del data["summary"]
    with pytest.raises(ValidationError):
        CoreResult.model_validate(data)


def test_unexpected_extra_field_forbidden() -> None:
    data = _valid_core_dict()
    data["surprise"] = "nope"
    with pytest.raises(ValidationError):
        CoreResult.model_validate(data)


# --------------------------------------------------------------------------- #
# TriageResult.from_core
# --------------------------------------------------------------------------- #
def test_from_core_carries_context_and_core_fields() -> None:
    core = CoreResult.model_validate(_valid_core_dict())
    ctx = [RetrievedContext(source="a.md", score=0.5)]
    result = TriageResult.from_core(core, ctx)

    assert isinstance(result, TriageResult)
    assert len(result.retrieved_context) == 1
    assert result.retrieved_context[0].source == "a.md"
    assert result.retrieved_context[0].score == 0.5
    assert result.summary == core.summary
    assert result.classification == core.classification
    assert result.classification_rationale == core.classification_rationale
    assert result.recommended_action == core.recommended_action
    assert result.confidence == core.confidence


# --------------------------------------------------------------------------- #
# LLM_OUTPUT_SCHEMA shape
# --------------------------------------------------------------------------- #
def test_llm_output_schema_contract() -> None:
    assert LLM_OUTPUT_SCHEMA["required"] == [
        "summary",
        "classification",
        "classification_rationale",
        "recommended_action",
        "confidence",
    ]
    assert LLM_OUTPUT_SCHEMA["additionalProperties"] is False
    props = LLM_OUTPUT_SCHEMA["properties"]
    assert props["classification"]["enum"] == ["TP", "FP"]
    assert props["confidence"]["enum"] == ["High", "Medium", "Low"]
