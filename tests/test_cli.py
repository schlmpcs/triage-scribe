"""CLI tests: error paths (offline, no key) plus an end-to-end happy path with a
stubbed LLM injected via monkeypatch."""

from __future__ import annotations

import json

from triage_scribe import cli
from triage_scribe.config import get_settings


class _FakeLLM:
    def summarize(self, system: str, user: str) -> dict:
        return {
            "summary": "Tor exit node brute-forced SSH with one successful login.",
            "classification": "TP",
            "classification_rationale": "successful auth from a Tor source against a prod auth server",
            "recommended_action": "follow brute_force_playbook.md; review deploy-svc",
            "confidence": "High",
        }


def test_cli_usage(capsys) -> None:
    assert cli.main([]) == 2
    assert "usage" in capsys.readouterr().err.lower()


def test_cli_missing_file(capsys) -> None:
    assert cli.main(["does_not_exist.json"]) == 1
    assert "not found" in capsys.readouterr().err


def test_cli_directory_path(capsys) -> None:
    # passing a directory must fail cleanly, not raise IsADirectoryError
    assert cli.main(["kb"]) == 1
    assert "cannot read" in capsys.readouterr().err.lower()


def test_cli_invalid_json(tmp_path, capsys) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json", encoding="utf-8")
    assert cli.main([str(bad)]) == 1
    assert "invalid json" in capsys.readouterr().err.lower()


def test_cli_empty_offense(tmp_path, capsys) -> None:
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    assert cli.main([str(empty)]) == 1
    assert "offense" in capsys.readouterr().err.lower()


def test_cli_happy_path(monkeypatch, capsys) -> None:
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("KB_DIR", "kb")
    monkeypatch.setattr("triage_scribe.service.get_llm", lambda settings: _FakeLLM())
    get_settings.cache_clear()
    try:
        rc = cli.main(["kb/Offense"])
        out = capsys.readouterr().out
    finally:
        get_settings.cache_clear()

    assert rc == 0
    data = json.loads(out)
    assert data["classification"] == "TP"
    assert data["confidence"] == "High"
    assert data["retrieved_context"]
