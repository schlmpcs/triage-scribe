"""Prompt assembler: turn an offense + retrieved KB context into LLM prompts.

Pure string assembly — no network, no provider SDK. The system prompt fixes the
analyst role and the output contract; the user prompt renders the offense's
decision-relevant fields, explicitly surfacing any successful-authentication
event (the FP-vs-TP signal, SPEC §1), and appends the retrieved KB context
labeled by source.
"""

from __future__ import annotations

from .models import Offense, RetrievedChunk

_NA = "n/a"

SYSTEM_PROMPT = """\
You are a SOC L1 triage assistant. Your job is the first-pass triage of a SIEM \
offense: classify it and recommend an action for a human analyst to review.

Ground rules:
- Base your classification and recommended action ONLY on the offense fields and \
the provided knowledge-base (KB) context below. Do not invent IOCs, hostnames, \
threat-intel, or any external facts that are not present in the offense or the KB.
- If a successful authentication occurred during a brute-force burst, treat it as \
the decision signal and follow the playbook's escalation guidance in the KB \
context — a successful login amid failed attempts is materially different from \
failures alone.
- Calibrate confidence to the strength of the evidence. Reserve "High" for \
cases with direct evidence of compromise (e.g. a successful authentication \
during the burst) or an unambiguous, KB-documented false-positive pattern. When \
the call rests on weaker or circumstantial signals (e.g. an external source and \
critical target but no successful authentication), use "Medium". Use "Low" when \
the offense is too sparse to decide.
- Your output must conform to the required schema. classification is exactly \
"TP" (true positive) or "FP" (false positive). confidence is exactly one of \
"High", "Medium", or "Low". Provide a concise summary, a classification \
rationale grounded in the offense and KB context, and a recommended action."""


def _fmt(value: object | None) -> str:
    """Render an optional field, falling back to ``n/a`` when absent."""
    if value is None:
        return _NA
    text = str(value).strip()
    return text or _NA


def _render_top_event(index: int, event: object) -> str:
    """Render a single ``TopEvent`` row as a labeled line."""
    parts = [
        f"username={_fmt(getattr(event, 'username', None))}",
        f"event_outcome={_fmt(getattr(event, 'event_outcome', None))}",
        f"destinationport={_fmt(getattr(event, 'destinationport', None))}",
        f"low_level_category={_fmt(getattr(event, 'low_level_category', None))}",
        f"count={_fmt(getattr(event, 'count', None))}",
    ]
    return f"  - event {index}: " + ", ".join(parts)


def _render_offense(offense: Offense) -> str:
    """Render the decision-relevant offense fields as labeled text."""
    lines = [
        "OFFENSE",
        f"description: {_fmt(offense.description)}",
        f"offenseSource: {_fmt(offense.offenseSource)}",
        f"attackerDescription (source IP / rDNS / Tor hint): "
        f"{_fmt(offense.attackerDescription)}",
        f"target: {_fmt(offense.target)}",
        f"targetDescription: {_fmt(offense.targetDescription)}",
        f"targetNetwork: {_fmt(offense.targetNetwork)}",
        f"magnitude: {_fmt(offense.magnitude)}, "
        f"credibility: {_fmt(offense.credibility)}, "
        f"severity: {_fmt(offense.severity)}, "
        f"relevance: {_fmt(offense.relevance)}",
        f"eventCount: {_fmt(offense.eventCount)}, "
        f"categoryCount: {_fmt(offense.categoryCount)}, "
        f"formattedDuration: {_fmt(offense.formattedDuration)}",
        f"startTime: {_fmt(offense.startTime)}, endTime: {_fmt(offense.endTime)}",
    ]
    return "\n".join(lines)


def _render_events(offense: Offense) -> str:
    """Render the top events, with the successful-auth signal called out first."""
    lines = ["TOP EVENTS"]
    if not offense.top_events:
        lines.append("  (none)")
    else:
        for i, event in enumerate(offense.top_events, start=1):
            lines.append(_render_top_event(i, event))

    successes = offense.successful_auth_events()
    lines.append("")
    lines.append("DECISION SIGNAL — successful authentication events")
    if successes:
        for event in successes:
            user = _fmt(event.username)
            lines.append(
                f"  - SUCCESSFUL AUTHENTICATION (event_outcome=success) "
                f"for username={user}"
            )
    else:
        lines.append("  - none observed")
    return "\n".join(lines)


def _render_context(chunks: list[RetrievedChunk]) -> str:
    """Render retrieved KB chunks, each labeled with its source."""
    lines = ["KB CONTEXT"]
    if not chunks:
        lines.append("  (no context retrieved)")
        return "\n".join(lines)
    for chunk in chunks:
        lines.append(f"[source: {_fmt(chunk.source)}]")
        lines.append(_fmt(chunk.text))
        lines.append("")
    return "\n".join(lines).rstrip()


def build_prompt(offense: Offense, chunks: list[RetrievedChunk]) -> tuple[str, str]:
    """Assemble the ``(system, user)`` prompt pair for the LLM.

    The user prompt renders the offense's decision-relevant fields and top
    events, explicitly surfaces any successful-authentication event, then
    appends the retrieved KB context labeled by source. Missing optional fields
    are shown as ``n/a`` rather than raising.
    """
    user = "\n\n".join(
        [
            _render_offense(offense),
            _render_events(offense),
            _render_context(chunks),
        ]
    )
    return SYSTEM_PROMPT, user
