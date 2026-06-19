"""Tests for the prompt assembler (SPEC §6: prompt builder)."""

from __future__ import annotations

import pytest

from triage_scribe.models import Offense, RetrievedChunk, TopEvent
from triage_scribe.prompt import build_prompt


@pytest.fixture
def offense() -> Offense:
    return Offense(
        description="Brute-force burst against production auth server",
        offenseSource="203.0.113.7",
        attackerDescription="203.0.113.7 (rdns: tor-exit.example.net) — Tor exit node",
        target="auth01.prod",
        targetDescription="Critical production authentication server",
        targetNetwork="prod-dmz",
        magnitude=8,
        credibility=7,
        severity=9,
        relevance=6,
        eventCount=412,
        categoryCount=3,
        formattedDuration="00:14:21",
        startTime="2026-06-19T10:00:00Z",
        endTime="2026-06-19T10:14:21Z",
        top_events=[
            TopEvent(
                username="admin",
                event_outcome="failure",
                destinationport=22,
                low_level_category="User Login Failure",
                count=400,
            ),
            TopEvent(
                username="deploy-svc",
                event_outcome="success",
                destinationport=22,
                low_level_category="User Login Success",
                count=1,
            ),
        ],
    )


@pytest.fixture
def chunks() -> list[RetrievedChunk]:
    return [
        RetrievedChunk(
            text="Escalate when a successful login follows a brute-force burst.",
            source="brute_force_playbook.md",
            score=0.91,
        ),
        RetrievedChunk(
            text="Tor exit nodes anonymize the true source IP of an attacker.",
            source="tor_exit_nodes.md",
            score=0.83,
        ),
    ]


def test_system_prompt_states_role_rules_and_labels(offense, chunks):
    system, _ = build_prompt(offense, chunks)
    lower = system.lower()
    assert "soc" in lower and "triage" in lower
    # escalation-on-successful-auth rule
    assert "successful authentication" in lower
    assert "escalat" in lower
    # do-not-invent rule
    assert "do not invent" in lower
    # allowed classification labels
    assert "TP" in system and "FP" in system
    # confidence labels
    assert "High" in system and "Medium" in system and "Low" in system


def test_system_prompt_includes_confidence_rubric(offense, chunks):
    system, _ = build_prompt(offense, chunks)
    lower = system.lower()
    # The rubric must tell the model HOW to pick a confidence level, not just
    # which labels are allowed.
    assert "calibrate confidence" in lower
    assert "reserve" in lower
    # "High" is reserved for direct evidence of compromise (a successful auth).
    high_clause = lower[lower.index("reserve") : lower.index("medium")]
    assert "high" in high_clause
    assert "direct evidence of compromise" in high_clause
    assert "successful authentication" in high_clause
    # "Medium" is the weaker/circumstantial case: no successful authentication.
    assert "no successful authentication" in lower


def test_user_prompt_renders_offense_and_decision_signal(offense, chunks):
    _, user = build_prompt(offense, chunks)
    assert "Brute-force burst against production auth server" in user
    assert "deploy-svc" in user
    assert "success" in user
    assert "22" in user
    assert "auth01.prod" in user
    assert "Tor exit node" in user


def test_user_prompt_calls_out_successful_auth_with_username(offense, chunks):
    _, user = build_prompt(offense, chunks)
    # The success event must be explicitly surfaced, tied to its username.
    decision_section = user[user.index("DECISION SIGNAL") :]
    assert "deploy-svc" in decision_section
    assert "success" in decision_section.lower()


def test_user_prompt_includes_both_chunks_with_sources(offense, chunks):
    _, user = build_prompt(offense, chunks)
    assert "[source: brute_force_playbook.md]" in user
    assert "[source: tor_exit_nodes.md]" in user
    assert "Escalate when a successful login follows a brute-force burst." in user
    assert "Tor exit nodes anonymize the true source IP of an attacker." in user


def test_tolerates_none_fields_without_raising():
    offense = Offense(
        description="Minimal offense",
        top_events=[TopEvent(event_outcome="failure")],
    )
    system, user = build_prompt(offense, [])
    assert "Minimal offense" in user
    # Missing optional fields render as n/a rather than raising.
    assert "n/a" in user
    # No context retrieved is handled gracefully.
    assert "no context retrieved" in user
    assert system


def test_no_successful_auth_reports_none_observed():
    offense = Offense(
        description="All failures",
        top_events=[
            TopEvent(username="root", event_outcome="failure", count=50),
        ],
    )
    _, user = build_prompt(offense, [])
    decision_section = user[user.index("DECISION SIGNAL") :]
    assert "none observed" in decision_section
