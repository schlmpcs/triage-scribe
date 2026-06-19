# Hand-off: pin LLM determinism + add a confidence rubric

Paste the block below into a fresh Claude Code session in this repo.

---

You are working in the **Triage Scribe** repo. Read `CLAUDE.md` and `SPEC.md`
first — follow the four-phase superpowers workflow and the TDD rule (RED → GREEN
→ REFACTOR; no production code without a failing test driving it). Stay inside
SPEC §2 scope. Do **not** commit, and do **not** add `Co-Authored-By` trailers.

## Why

We ran the seven fixtures in `samples/` (see `samples/baseline-results.md`).
Classification is stable, but on the deliberately borderline fixture
`samples/ambiguous_external_no_success.json` the **confidence** flips between
runs (TP/High vs TP/Medium) on identical input. Two root causes:

1. **No determinism pin.** `OpenAICompatibleLLM.summarize` (`triage_scribe/llm.py`)
   builds the request without a `temperature`, so the provider samples at its
   default. Same offense → different output.
2. **No confidence rubric.** `SYSTEM_PROMPT` (`triage_scribe/prompt.py`)
   constrains the *allowed* confidence values but never says *how to choose*
   among them, so the model free-hands High vs Medium.

## Make exactly these two changes

### Change 1 — pin temperature (default 0, configurable via env)

- `triage_scribe/config.py`: add to the LLM section of `Settings`:
  `llm_temperature: float = 0.0`  (env var `LLM_TEMPERATURE`).
- `triage_scribe/llm.py`:
  - Add a `temperature: float = 0.0` parameter to **both** `AnthropicLLM.__init__`
    and `OpenAICompatibleLLM.__init__`; store as `self._temperature`.
  - Include it in each request: `temperature=self._temperature` in the Anthropic
    `messages.create(...)` call, and `"temperature": self._temperature` in the
    `OpenAICompatibleLLM` `request` dict.
  - In `get_llm(...)`, pass `settings.llm_temperature` into both constructors.
- `.env.example`: document `LLM_TEMPERATURE=0` with a one-line comment
  (deterministic by default; raise for more varied wording).

> ⚠️ **Test gotcha:** the helper `_openai_compatible_with_fake_client` in
> `tests/test_llm.py` constructs the backend via `__new__` and sets each `_…`
> attribute by hand. Add `llm._temperature = 0.0` there, or every existing
> OpenAI-compat test will `AttributeError` once `summarize` reads it.

> ⚠️ **DeepSeek caveat:** the active provider is DeepSeek (`forced_tool_choice=
> False`, the "thinking" path). Confirm via the live smoke that DeepSeek accepts
> `temperature` on that model. If — and only if — the API rejects it, omit
> `temperature` on the reasoning path rather than hardcoding a workaround, and
> note it in a comment.

### Change 2 — add a confidence rubric to the system prompt

In `triage_scribe/prompt.py`, extend `SYSTEM_PROMPT`'s ground rules with a
calibration rule. Use wording equivalent to:

> Calibrate confidence to the strength of the evidence. Reserve **"High"** for
> cases with direct evidence of compromise (e.g. a successful authentication
> during the burst) or an unambiguous, KB-documented false-positive pattern. When
> the call rests on weaker/circumstantial signals (e.g. an external source and
> critical target but **no** successful authentication), use **"Medium"**. Use
> **"Low"** when the offense is too sparse to decide.

This must keep the golden case (`kb/Offense`, has a successful auth) at **High**.

## TDD order (write the failing test first, each step)

1. **RED** `tests/test_llm.py`: assert `completions.request["temperature"] == 0`
   in the forced-tool test (and update the fake-client helper as noted). Add an
   assertion that `get_llm(...)` threads the setting:
   `llm._temperature == 0.0`. → implement Change 1 → **GREEN**.
2. **RED** `tests/test_prompt.py`: extend
   `test_system_prompt_states_role_rules_and_labels` (or add a test) asserting
   the rubric is present — e.g. `"reserve" in system.lower()` and that High is
   tied to a successful authentication. → implement Change 2 → **GREEN**.
3. Add one config assertion (in `tests/test_llm.py` or a new `tests/test_config.py`):
   `Settings(_env_file=None).llm_temperature == 0.0`.

Do **not** add a flaky assertion that the live model returns Medium on the
ambiguous fixture — offline tests must stay deterministic and key-free. The
live smoke (`tests/test_live.py`) keeps asserting golden = **TP/High**.

## Verify before declaring done

```bash
pytest -q                                   # full offline suite, must be green
python -m triage_scribe.cli kb/Offense      # golden → still TP / High
pytest -q -m live                           # key-gated DeepSeek smoke (confirms temperature is accepted)
```

Then regenerate the baseline and confirm the confidence column stops wobbling:

```bash
for f in samples/*.json; do
  echo "=== $(basename "$f") ==="
  docker run --rm --env-file .env -v "$PWD/samples:/data:ro" triage-scribe "/data/$(basename "$f")"
done
```

Run that loop twice — `ambiguous_external_no_success.json` should now return the
**same** confidence both times (expected: TP/Medium). Update
`samples/baseline-results.md` with the new run (set the temperature row to `0`,
drop the non-determinism caveat). Keep `ruff`/`black` clean and type hints on
public functions. Report the before/after honestly, including the live-smoke
result.
