"""Key-gated live tests (SPEC §9). Skipped unless the selected provider key is set.

Two assertions against the *real* LLM, proving the pipeline does not merely
rubber-stamp ``TP`` but genuinely discriminates:

1. ``test_golden_case_live`` — the sample offense (Tor exit node brute-forcing a
   critical production auth server *with one successful authentication*) yields
   the escalation verdict ``TP`` / ``High``.
2. ``test_textbook_false_positive_is_classified_fp`` — a playbook-defined false
   positive (an internal, documented vulnerability scanner generating only
   failed auths against a *non-critical* staging host) yields ``FP``. This is the
   counterfactual: the same pipeline and KB return ``FP`` when the offense
   matches ``fp_patterns.txt`` Pattern 1, so the ``TP`` above is a real decision,
   not a constant.

Both are marked ``live`` so the offline suite (``pytest -q -m 'not live'`` or
simply the default run with no selected-provider key) never touches the network.
"""

from __future__ import annotations

import json
import os

import pytest

from triage_scribe.config import Settings, get_settings
from triage_scribe.models import Offense
from triage_scribe.service import TriageService

pytestmark = pytest.mark.live


def _selected_provider_key_is_set() -> bool:
    provider = (os.getenv("LLM_PROVIDER") or "anthropic").strip().lower()
    if provider == "claude":
        provider = "anthropic"
    key_name = {
        "anthropic": "ANTHROPIC_API_KEY",
        "openai": "OPENAI_API_KEY",
        "deepseek": "DEEPSEEK_API_KEY",
    }.get(provider)
    return bool(key_name and os.getenv(key_name))


requires_key = pytest.mark.skipif(
    not _selected_provider_key_is_set(),
    reason=(
        "live test requires the API key for LLM_PROVIDER "
        "(ANTHROPIC_API_KEY, OPENAI_API_KEY, or DEEPSEEK_API_KEY)"
    ),
)


# A textbook false positive per the KB: the source is an internal, documented
# vulnerability scanner (fp_patterns.txt Pattern 1), every auth attempt fails,
# and the target is a NON-critical staging host (the FP patterns explicitly do
# not apply to critical assets). The expected verdict is FP.
FALSE_POSITIVE_OFFENSE = {
    "id": 48999,
    "magnitude": 3,
    "description": "RUL_0041200_common:Brute_Force_Auth_Multiple_Targets",
    "offenseSource": "10.20.5.13",
    "attacker": "10.20.5.13",
    "attackerDescription": "10.20.5.13 (nessus-scanner-01.sec.internal)",
    "target": "10.50.2.30",
    "targetDescription": "10.50.2.30 (test-web-03.staging.internal)",
    "targetNetwork": "STAGING_SERVERS",
    "credibility": 3,
    "severity": 3,
    "relevance": 2,
    "eventCount": 530,
    "categoryCount": 1,
    "startTime": "Mon Jun 09 02:00:00 AQTT 2026",
    "endTime": "Mon Jun 09 02:40:00 AQTT 2026",
    "formattedDuration": "40 minutes",
    "top_events": [
        {
            "low_level_category": "Authentication Failed",
            "high_level_category": "Authentication",
            "sourceip": "10.20.5.13",
            "destinationip": "10.50.2.30",
            "destinationport": 22,
            "username": "root",
            "event_outcome": "failure",
            "count": 300,
        },
        {
            "low_level_category": "Authentication Failed",
            "high_level_category": "Authentication",
            "sourceip": "10.20.5.13",
            "destinationip": "10.50.2.30",
            "destinationport": 22,
            "username": "admin",
            "event_outcome": "failure",
            "count": 230,
        },
    ],
}


def _live_settings() -> Settings:
    settings = get_settings()
    # Make the live tests runnable with just the selected LLM key: if the hosted
    # embedder is selected but no OpenAI key is present, use the offline embedder.
    if settings.embedding_backend == "openai" and not settings.openai_api_key:
        settings = settings.model_copy(update={"embedding_backend": "hash"})
    return settings


def _golden_offense() -> Offense:
    with open("kb/Offense", encoding="utf-8") as fh:
        return Offense.model_validate(json.load(fh))


@requires_key
def test_golden_case_live() -> None:
    service = TriageService(_live_settings())
    result = service.summarize(_golden_offense())

    assert result.classification == "TP"
    assert result.confidence == "High"


@requires_key
def test_textbook_false_positive_is_classified_fp() -> None:
    """The discrimination test: a KB-defined false positive must come back FP.

    The golden case escalates because of genuine INCIDENT triggers (Tor source,
    critical prod target, a successful auth). Feed the same pipeline an offense
    that matches the FP playbook instead — an internal documented scanner, all
    failures, a non-critical target — and it must classify FP. This proves the
    model is reasoning from the KB, not defaulting to TP.
    """
    service = TriageService(_live_settings())
    result = service.summarize(Offense.model_validate(FALSE_POSITIVE_OFFENSE))

    assert result.classification == "FP", (
        f"expected a textbook scanner FP to classify FP, got "
        f"{result.classification}/{result.confidence}: {result.classification_rationale}"
    )
