"""Typed models for the offense (input) and triage result (output).

These are the shared contracts every pipeline stage builds against. Input is
parsed into :class:`Offense` at the boundary; LLM output is validated against
:class:`CoreResult` / the §5 schema before a :class:`TriageResult` is returned.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

Classification = Literal["TP", "FP"]
ConfidenceLevel = Literal["High", "Medium", "Low"]


# --------------------------------------------------------------------------- #
# Input: offense JSON
# --------------------------------------------------------------------------- #
class TopEvent(BaseModel):
    """One aggregated event row from the offense's ``top_events`` list."""

    model_config = ConfigDict(extra="ignore")

    qid: Optional[int] = None
    low_level_category: Optional[str] = None
    high_level_category: Optional[str] = None
    sourceip: Optional[str] = None
    sourceport: Optional[int] = None
    destinationip: Optional[str] = None
    destinationport: Optional[int] = None
    username: Optional[str] = None
    event_outcome: Optional[str] = None
    PROTOCOLNAME: Optional[str] = None
    count: Optional[int] = None


class Offense(BaseModel):
    """A single SIEM offense.

    Tolerant of missing optional fields; only an empty/meaningless object
    (no description, source, attacker, target, or events) is rejected.
    """

    model_config = ConfigDict(extra="ignore")

    id: Optional[int] = None
    magnitude: Optional[int] = None
    description: Optional[str] = None
    offenseSource: Optional[str] = None
    formattedOffenseType: Optional[str] = None
    offenseMapperType: Optional[str] = None
    attacker: Optional[str] = None
    attackerDescription: Optional[str] = None
    target: Optional[str] = None
    targetDescription: Optional[str] = None
    targetNetwork: Optional[str] = None
    domainName: Optional[str] = None
    credibility: Optional[int] = None
    severity: Optional[int] = None
    relevance: Optional[int] = None
    eventCount: Optional[int] = None
    eventDescription: Optional[str] = None
    categoryCount: Optional[int] = None
    attackerCount: Optional[int] = None
    targetCount: Optional[int] = None
    startTime: Optional[str] = None
    endTime: Optional[str] = None
    formattedDuration: Optional[str] = None
    closedWithCustomizedReason: Optional[bool] = None
    archived: Optional[int] = None
    top_events: list[TopEvent] = Field(default_factory=list)

    @model_validator(mode="after")
    def _reject_empty(self) -> "Offense":
        if not (
            self.description
            or self.offenseSource
            or self.attacker
            or self.target
            or self.top_events
        ):
            raise ValueError(
                "offense is empty or missing all identifying fields "
                "(description / offenseSource / attacker / target / top_events)"
            )
        return self

    def successful_auth_events(self) -> list[TopEvent]:
        """Return events whose outcome is a successful authentication.

        This is *the* decision signal: a successful auth amid a brute-force
        burst is the playbook's escalation trigger.
        """
        return [
            e for e in self.top_events if (e.event_outcome or "").lower() == "success"
        ]


# --------------------------------------------------------------------------- #
# Internal: ingestion / retrieval
# --------------------------------------------------------------------------- #
class Document(BaseModel):
    """A raw KB document with source metadata (loader output)."""

    source: str
    doc_type: str
    text: str


class Chunk(BaseModel):
    """A chunk of a KB document, carrying its source metadata."""

    text: str
    source: str
    doc_type: str


class RetrievedChunk(BaseModel):
    """A chunk returned by retrieval, with its similarity score."""

    text: str
    source: str
    score: float


# --------------------------------------------------------------------------- #
# Output: triage result (§5 contract)
# --------------------------------------------------------------------------- #
class RetrievedContext(BaseModel):
    """Provenance entry: which KB source was retrieved, and its score."""

    source: str
    score: float


class CoreResult(BaseModel):
    """The five fields the LLM must produce. Validated before return; one
    bounded retry on failure (SPEC §7.5)."""

    model_config = ConfigDict(extra="forbid")

    summary: str
    classification: Classification
    classification_rationale: str
    recommended_action: str
    confidence: ConfidenceLevel


class TriageResult(BaseModel):
    """The full structured AI-summary returned to the analyst (§5)."""

    model_config = ConfigDict(extra="forbid")

    summary: str
    classification: Classification
    classification_rationale: str
    recommended_action: str
    confidence: ConfidenceLevel
    retrieved_context: list[RetrievedContext] = Field(default_factory=list)

    @classmethod
    def from_core(
        cls, core: CoreResult, retrieved_context: list[RetrievedContext]
    ) -> "TriageResult":
        return cls(**core.model_dump(), retrieved_context=retrieved_context)


# The JSON schema the LLM must satisfy (the §5 core fields). Used as the
# ``input_schema`` of the forced ``submit_triage`` tool. ``additionalProperties``
# is false and every field is required so the contract is unambiguous.
LLM_OUTPUT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "Plain-language description of what happened in the offense.",
        },
        "classification": {
            "type": "string",
            "enum": ["TP", "FP"],
            "description": "Most likely class: TP (true positive) or FP (false positive).",
        },
        "classification_rationale": {
            "type": "string",
            "description": "Short justification grounded in the offense and the provided KB context.",
        },
        "recommended_action": {
            "type": "string",
            "description": "Recommended analyst action and/or a reference to the relevant playbook.",
        },
        "confidence": {
            "type": "string",
            "enum": ["High", "Medium", "Low"],
            "description": "Confidence in the classification.",
        },
    },
    "required": [
        "summary",
        "classification",
        "classification_rationale",
        "recommended_action",
        "confidence",
    ],
    "additionalProperties": False,
}
