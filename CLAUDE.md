# CLAUDE.md — Triage Scribe

Implementation rules for this repo. Read `SPEC.md` first; it is the source of
truth for scope. **Stay inside that scope** — if a thing isn't needed to satisfy
SPEC §2, don't build it (SPEC §3 lists the non-goals).

---

## Project

**Triage Scribe** — a Python service that turns a SIEM offense JSON into a
structured, analyst-ready AI-summary using RAG over a small SOC knowledge base.
Python 3.10+. No UI, no DB, no auth, no deploy.

---

## How to work (superpowers workflow)

Work in four explicit phases. Do not skip ahead.

1. **Brainstorm / clarify** — confirm understanding against `SPEC.md`. Surface
   ambiguities and decide defaults *before* coding. One decision, one place.
2. **Plan** — write a short ordered task plan (use the task tools). Each task is
   independently testable and maps to a SPEC stage. Get the plan straight before
   touching code.
3. **Implement with TDD** — for each task: **RED** (write a failing test) →
   **GREEN** (minimal code to pass) → **REFACTOR** (clean up, tests still green).
   Never write production code without a failing test driving it.
4. **Verify** — run the full suite + the golden case (SPEC §9). Confirm the end-
   to-end command actually works before declaring done. Report results honestly,
   including failures and skips.

Delegate wide/independent work (e.g. researching a library, sweeping for an
issue) to subagents and keep the conclusion, not the file dumps. Keep the main
thread focused on the build.

---

## Engineering rules

- **Scope discipline.** Build SPEC §2 and nothing more. The HTTP wrapper and
  hosted-embeddings path are optional — only if core is done and tested.
- **No hardcoded knowledge.** The vector store is built from `kb/` at startup.
  Never embed playbook facts, IOCs, or pre-baked vectors in source.
- **One stage per module** (SPEC §6 layout). Pure functions where possible;
  push side effects (network, env, fs) to the edges (`llm.py`, `ingest/`,
  `config.py`) so the core is unit-testable without a network.
- **Provider-agnostic seams.** LLM and embedder sit behind a thin interface so a
  mock can replace them in tests. No provider SDK imports in pipeline logic.
- **Validate at the boundaries.** Parse the offense into a typed model on input;
  validate the LLM output against the §5 schema on output. One bounded retry on
  schema-invalid LLM output, then fail loudly.
- **Config via env, never secrets in code.** Maintain `.env.example`. Read keys
  through `config.py` only.
- **Determinism in tests.** Unit + integration tests must pass offline with no
  API key. The live LLM test is key-gated and skipped otherwise.
- **Errors are explicit.** Fail with a clear message on empty/invalid offense,
  missing KB dir, or unrecoverable LLM/schema failure. No silent fallbacks that
  fabricate a result.
- **Never co-author git commits.** Do not add `Co-Authored-By` trailers or any
  similar attribution to commit messages.

---

## Code style

- Type hints on all public functions; `pydantic` models for offense + result.
- Small, named functions over clever one-liners. Match the surrounding style.
- Docstrings only where intent isn't obvious from the name. Keep comment density
  at the level of the existing file.
- `ruff`/`black`-clean. No dead code, no commented-out blocks, no TODOs left in
  the deliverable.
- Dependencies: minimal and pinned. Justify each one against a SPEC need.

---

## The decision signal (don't lose it)

The sample offense hinges on **one successful authentication** during a
brute-force burst from a **Tor exit node** against a **critical production auth
server**. The query builder and prompt **must** surface the `event_outcome:
"success"` event — it is the difference between FP and TP. The golden case
(SPEC §9) asserts `TP` / `High`; treat it as a regression gate.

---

## Definition of done (gate before "finished")

- [ ] `kb/` ingested into the vector store at startup, from files (not hardcoded).
- [ ] One documented command produces a §5-valid AI-summary for the sample offense.
- [ ] Golden case yields `classification: TP`, `confidence: High`.
- [ ] Unit + mocked-integration tests pass offline.
- [ ] `README.md`: setup, env, run command, design notes, golden example.
- [ ] `.env.example` present; no real secrets committed.
- [ ] No scope creep beyond SPEC §2.

---

## Commands (fill in once toolchain is set)

```bash
# install
pip install -e .            # or: pip install -r requirements.txt

# run on the sample offense
python -m triage_scribe.cli kb/Offense

# tests (offline)
pytest -q

# live smoke (needs the API key for LLM_PROVIDER)
pytest -q -m live
```
