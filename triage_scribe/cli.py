"""CLI entrypoint: read an offense JSON file, print the AI-summary as JSON.

    python -m triage_scribe.cli kb/Offense

Reads keys/config from the environment (see .env.example). Fails with a clear
message and a non-zero exit code on bad input, a missing KB, or an
unrecoverable LLM/schema failure.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .config import get_settings
from .models import Offense
from .service import TriageService

_USAGE = "usage: python -m triage_scribe.cli <offense.json>"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:]) if argv is None else list(argv)
    if len(args) != 1:
        print(_USAGE, file=sys.stderr)
        return 2

    path = Path(args[0])
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        print(f"error: offense file not found: {path}", file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError) as exc:
        print(f"error: cannot read offense file {path}: {exc}", file=sys.stderr)
        return 1

    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        print(f"error: invalid JSON in {path}: {exc}", file=sys.stderr)
        return 1

    try:
        offense = Offense.model_validate(raw)
    except ValidationError as exc:
        print(f"error: empty or invalid offense: {exc}", file=sys.stderr)
        return 1

    try:
        service = TriageService(get_settings())
        result = service.summarize(offense)
    except Exception as exc:  # surface a clear message; no silent fallback
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(result.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
