# Triage Scribe

AI-assisted **first-pass triage** for SOC offenses. You give it a single SIEM
offense as JSON; it retrieves the relevant pieces of a small SOC knowledge base,
asks an LLM to reason over them, and returns a structured, analyst-ready
**AI-summary**: what happened, whether it's a true or false positive, the
recommended action, and a confidence level.

It automates the *first step* of triage. The analyst still makes the final
call — the output is decision-support, not an action.

See [`SPEC.md`](SPEC.md) for the full specification; this README is the practical
guide to running, configuring, and testing it.

---

## Table of contents

- [What it produces](#what-it-produces)
- [How it works](#how-it-works)
- [Quickstart](#quickstart)
- [One-command demo](#one-command-demo-make)
- [Run with Docker](#run-with-docker)
- [Configuration](#configuration-env--env)
- [Choosing a provider](#choosing-a-provider)
- [Output contract](#output-contract)
- [Golden example](#golden-example)
- [Results across providers](#results-across-providers)
- [Testing](#testing)
- [Design notes](#design-notes)
- [Future work & improvements](#future-work--improvements)
- [Project layout](#project-layout)
- [Scope](#scope)

---

## What it produces

For the bundled sample offense — a Tor exit node brute-forcing a critical
production auth server, with **one successful login** — it returns a single JSON
object like this:

```json
{
  "summary": "Brute-force SSH attack from Tor exit node 185.220.101.47 against production auth server auth-server-prod-01, with one successful authentication as deploy-svc.",
  "classification": "TP",
  "classification_rationale": "A successful authentication during a brute-force burst from a Tor exit node against a critical production asset matches the playbook's INCIDENT triggers.",
  "recommended_action": "Escalate as INCIDENT per brute_force_playbook.md; review and contain the deploy-svc account.",
  "confidence": "High",
  "retrieved_context": [{ "source": "brute_force_playbook.md", "score": 0.20 }]
}
```

The classification (`TP`/`FP`) and confidence (`High`/`Medium`/`Low`) are
constrained to fixed values and validated before the result is returned. The
`retrieved_context` is optional provenance so you can audit *why* the model said
what it did.

---

## How it works

A linear RAG pipeline, one module per stage — no framework, no magic:

```
offense.json
   │
   ▼
[1] ingest (startup, once)   kb/ → loader → chunker → embedder → in-memory vector store
   │
   ▼
[2] build_query(offense)     offense → focused natural-language query
   │
   ▼
[3] retrieve(query, k)       cosine top-k chunks (+ scores, sources), deduped
   │
   ▼
[4] build_prompt(...)        system + user prompt (offense + labeled KB context)
   │
   ▼
[5] llm.summarize(prompt)    selected LLM via structured output → schema-enforced object
   │
   ▼
result (validated; one bounded retry on schema-invalid output)
```

Two principles run through the whole thing:

- **No hardcoded knowledge.** The vector store is built fresh from the files in
  `kb/` at every startup. No playbook facts, IOCs, or pre-baked vectors live in
  source code.
- **Side effects at the edges.** Network, env, and filesystem access live in
  `llm.py`, `ingest/`, and `config.py`. The core (query building, prompt
  assembly, retrieval, validation) is pure and unit-testable with no network.

---

## Quickstart

Requires Python 3.10+. Embeddings use the OpenAI API, so the simplest single-key
path is OpenAI as the LLM too — then one `OPENAI_API_KEY` covers both the LLM and
embeddings. With Anthropic or DeepSeek as the LLM, also supply an `OPENAI_API_KEY`
for embeddings.

```bash
# 1. Create a virtualenv and install
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"           # or: pip install -r requirements.txt

# 2. Configure: copy the template and fill in your key
cp .env.example .env
#    Then edit .env — see "Choosing a provider" below.

# 3. Run on the sample offense
python -m triage_scribe.cli kb/Offense
```

The command reads the offense JSON, runs the pipeline, and prints the AI-summary
as JSON to stdout. It exits non-zero with a clear message on an empty/invalid
offense, a missing KB directory, or an unrecoverable LLM/schema failure.

**A minimal single-key `.env` (OpenAI — one key for the LLM *and* embeddings):**

```ini
LLM_PROVIDER=openai
LLM_MODEL=gpt-5.4-mini
OPENAI_API_KEY=sk-...
```

See [Choosing a provider](#choosing-a-provider) for the Anthropic and DeepSeek
setups (both also use an `OPENAI_API_KEY` for embeddings).

---

## One-command demo (`make`)

A `Makefile` wraps the whole story so a reviewer can run a single command:

```bash
make demo
```

It runs, in order: the offline test suite → a coverage report → the golden
regression gate in isolation → and, **if a provider key is present in `.env`**,
the live tests against the real LLM plus an end-to-end CLI run. Without a key,
the live step is clearly announced as skipped rather than failing.

Individual targets (run `make help` to list them):

| Target | What it does |
|---|---|
| `make install` | `pip install -e ".[dev]"` |
| `make test` | Offline suite — deterministic, no key, no network |
| `make cov` | Offline suite with a coverage report |
| `make golden` | The regression gate in isolation (golden `TP`/`High` + bounded retry) |
| `make run` | End-to-end CLI on the sample offense (loads `.env`) |
| `make live` | Live tests against the real LLM (loads `.env`; skipped without a key) |
| `make demo` | The full narrated sequence above |
| `make docker-build` | Build the container image (`triage-scribe:latest`) |
| `make docker-run` | Run the containerized CLI on the sample offense (passes `.env` if present) |

`run`, `live`, and `demo` source a local `.env` into the environment first;
`test`, `cov`, and `golden` never read `.env` — they stay hermetic.

---

## Run with Docker

A `Dockerfile` packages the CLI and the `kb/` knowledge base into a self-contained
image so you can run a triage without a local Python environment. Configuration
and your provider key are supplied **at run time** — secrets are never baked into
the image (`.env` is excluded by `.dockerignore`).

```bash
# Build the image (tag: triage-scribe:latest)
docker build -t triage-scribe .

# Run on the bundled sample offense, reading config + key from your .env
docker run --rm --env-file .env triage-scribe
```

That prints the same schema-valid AI-summary the CLI produces locally. The image
runs as a non-root user. Configuration — including the `OPENAI_API_KEY` used for
embeddings (and for the LLM when `LLM_PROVIDER=openai`) — is supplied at run time
via `--env-file .env`; no secrets are baked into the image.

**Triage your own offense** by mounting the file and passing its path:

```bash
docker run --rm --env-file .env \
  -v "$PWD/my-offense.json:/data/offense.json:ro" \
  triage-scribe /data/offense.json
```

**Docker Compose** wires the `.env` for you — handy for repeat runs. Because this
is a one-shot CLI (not a long-running server), use `run`, not `up`:

```bash
docker compose run --rm triage-scribe                 # bundled sample offense
docker compose run --rm triage-scribe /data/offense.json   # custom (see the commented volume)
```

Or via the `Makefile`:

```bash
make docker-build      # docker build -t triage-scribe:latest .
make docker-run        # runs the sample offense, passing .env if present
```

> This container is a convenience packaging of the CLI, not a hosted service:
> there is no HTTP endpoint, no orchestration, and no persistence — see
> [Scope](#scope).

---

## Configuration (env / `.env`)

All config is read from the environment (or a local `.env`) through `config.py`
only — keys never live in code. Copy `.env.example` to `.env` and fill in what
you need.

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `anthropic` (alias `claude`), `openai`, or `deepseek` |
| `LLM_MODEL` | *(provider default)* | Override the model id; blank → the provider's default below |
| `LLM_MAX_TOKENS` | `2048` | Max output tokens |
| `ANTHROPIC_API_KEY` | — | Required when `LLM_PROVIDER=anthropic`/`claude` |
| `OPENAI_API_KEY` | — | Required when `LLM_PROVIDER=openai`, **and** for OpenAI embeddings |
| `DEEPSEEK_API_KEY` | — | Required when `LLM_PROVIDER=deepseek` |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | DeepSeek OpenAI-compatible endpoint |
| `EMBEDDING_BACKEND` | `openai` | Hosted OpenAI embeddings (multilingual) |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | Hosted embedding model (when backend is `openai`) |
| `KB_DIR` | `./kb` | Knowledge-base directory |
| `RETRIEVAL_K` | `4` | Top-k chunks retrieved |
| `CHUNK_SIZE` | `800` | Chunk size (characters) |
| `CHUNK_OVERLAP` | `120` | Chunk overlap (characters, ~15%) |

**Provider default models** (used when `LLM_MODEL` is blank):

| Provider | Default model |
|---|---|
| `anthropic` / `claude` | `claude-opus-4-8` |
| `openai` | `gpt-5.4-mini` |
| `deepseek` | `deepseek-v4-flash` |

---

## Choosing a provider

The LLM and the embedder are independent choices. Pick one for each.

### LLM provider

| Provider | Key needed | Notes |
|---|---|---|
| **DeepSeek** | `DEEPSEEK_API_KEY` (+ `OPENAI_API_KEY`) | Reasoning ("thinking") models like `deepseek-v4-pro`. DeepSeek has no embeddings API, so add an `OPENAI_API_KEY` for retrieval. |
| **Anthropic** | `ANTHROPIC_API_KEY` (+ `OPENAI_API_KEY`) | `claude-opus-4-8` by default — strongest structured reasoning; add an `OPENAI_API_KEY` for embeddings. |
| **OpenAI** | `OPENAI_API_KEY` | One key covers both the LLM and hosted embeddings. |

**How structured output is enforced (and a provider quirk worth knowing).** The
result schema is enforced by steering the model to call a single `submit_triage`
tool whose parameters *are* the [output contract](#output-contract). OpenAI and
Anthropic support a **forced** named tool call — the strongest guarantee.
DeepSeek's thinking models *reject* a forced `tool_choice`, so for DeepSeek the
pipeline uses `tool_choice="auto"` and falls back to parsing the message body if
the model answers in text. Either way the returned object is validated against
the schema (with one bounded retry) before it reaches you.

### Embeddings

Retrieval uses **OpenAI hosted embeddings** (`text-embedding-3-small`) — semantic
and multilingual, which matters because the KB is in Russian while the offense and
query are English. This requires an `OPENAI_API_KEY` (the same key also serves as
the LLM key when `LLM_PROVIDER=openai`).

> **DeepSeek has no embeddings endpoint** — it serves only chat/reasoning models.
> If DeepSeek or Anthropic is your LLM, supply an `OPENAI_API_KEY` purely for
> embeddings. The embedder sits behind a thin interface, so swapping in another
> hosted embeddings provider is a small change.

---

## Output contract

A single JSON object, schema-validated before return (SPEC §5):

```jsonc
{
  "summary": "string — what happened, plain language",
  "classification": "TP" | "FP",
  "classification_rationale": "string — short justification",
  "recommended_action": "string — action and/or playbook reference",
  "confidence": "High" | "Medium" | "Low",
  "retrieved_context": [{ "source": "brute_force_playbook.md", "score": 0.82 }]
}
```

- `classification` and `confidence` are constrained to the allowed values.
- `retrieved_context` is optional provenance — included for auditability.

If the model returns something off-schema, the service retries **once** with a
corrective nudge, then fails loudly. It never fabricates a result.

---

## Golden example

The sample offense (`kb/Offense`) is a textbook escalation: an external **Tor
exit node** (`185.220.101.47`, rDNS `tor-exit-node-fra…`) brute-forcing SSH
(port 22) with generic usernames against a **critical production auth server**
(`auth-server-prod-01`, `PROD_SERVERS`) — **with one successful authentication**
(`deploy-svc`). The single most decision-relevant signal is that one
`event_outcome: "success"` event amid the failures; the query builder and prompt
surface it explicitly, because it tips a routine brute-force burst over into a
likely compromise.

**Expected verdict: `classification: TP`, `confidence: High`.**

Running `python -m triage_scribe.cli kb/Offense` (here on `deepseek-v4-pro` with
OpenAI `text-embedding-3-small` embeddings) produces — prose varies run to run;
the classification, confidence, and provenance shape are the contract:

```json
{
  "summary": "Brute-force SSH (port 22) attack from Tor exit node 185.220.101.47 (tor-exit-node-fra.example.net) against production auth server 10.14.8.22 (auth-server-prod-01). Over ~36 minutes: 412 failed attempts for root, 289 for admin, and 1 successful authentication for the service account deploy-svc.",
  "classification": "TP",
  "classification_rationale": "All three escalation criteria from the brute-force playbook are met: a successful authentication (deploy-svc) during the burst, a confirmed Tor exit node source, and a production critical target.",
  "recommended_action": "Escalate immediately as INCIDENT. Review deploy-svc activity on auth-server-prod-01 around the event window; check for lateral movement and persistence; rotate the account's credentials; consider blocking the Tor exit node IP.",
  "confidence": "High",
  "retrieved_context": [
    { "source": "brute_force_playbook.md", "score": 0.557 },
    { "source": "brute_force_playbook.md", "score": 0.530 },
    { "source": "brute_force_playbook.md", "score": 0.487 },
    { "source": "tor_exit_nodes.md",       "score": 0.423 }
  ]
}
```

(Scores are cosine similarities from the OpenAI `text-embedding-3-small` embedder;
the brute-force playbook and Tor note are the expected top sources.)

---

## Results across providers

The same eight fixtures (`kb/Offense` plus the seven in `samples/`) run through
both supported reasoning LLMs with everything else held constant — `temperature=0`
(pinned), OpenAI `text-embedding-3-small` embeddings, `RETRIEVAL_K=4`. Retrieval
is therefore identical across the two columns, so any difference is the LLM's
alone. One live run per cell, 2026-06-20.

| Fixture | Expected | DeepSeek `deepseek-v4-pro` | OpenAI `gpt-5.4-mini` |
|---|---|---|---|
| `kb/Offense` (golden) | TP / High | TP / High ✅ | TP / High ✅ |
| `tp_rdp_success_dc` | TP / High | TP / High ✅ | TP / High ✅ |
| `tp_winrm_success_cicd` | TP / High | TP / High ✅ | TP / High ✅ |
| `fp_internal_vuln_scanner` | FP | FP / High ✅ | FP / High ✅ |
| `fp_misconfigured_svc_account` | FP | FP / Medium ✅ | FP / Medium ✅ |
| `fp_lb_health_check` | FP | FP / High ✅ | FP / High ✅ |
| `ambiguous_external_no_success` | TP / Medium (gray) | TP / Medium ✅ | TP / High |
| `edge_partial_minimal` | TP | TP / High ✅ | TP / High ✅ |

**Reading it:**

- **Classification is identical and correct on both providers — 8/8.** The TP/FP
  decision never hinges on the model here; the pipeline and KB carry it. That is
  the property you want from a triage aid.
- **Confidence agrees on 7 of 8.** The lone split is the deliberately borderline
  `ambiguous_external_no_success`, engineered to lack the decisive
  `event_outcome: "success"` signal. DeepSeek returns **Medium**; OpenAI returns
  **High**. The confidence rubric in `SYSTEM_PROMPT` reserves *High* for direct
  evidence of compromise and asks for *Medium* on external/critical-but-no-success
  cases — so DeepSeek tracks the rubric more conservatively, while OpenAI is more
  assertive on circumstantial evidence. Both still classify it TP: exactly the
  human-review "gray zone" this fixture exists to probe.
- **Determinism caveat.** `temperature=0` is pinned, but both are *reasoning*
  models whose batched inference is not bit-reproducible; on the two genuinely
  borderline fixtures (`fp_misconfigured_svc_account`,
  `ambiguous_external_no_success`) confidence can shift by one level between runs,
  while **classification stays put**. See
  [`samples/baseline-results.md`](samples/baseline-results.md) for per-fixture
  retrieval scores and the repeated-run determinism notes.

---

## Testing

```bash
make test                 # offline: unit + mocked-integration, no key, no network
make live                 # live tests against the real LLM (loads .env)
make cov                  # offline suite + coverage report
```

Or directly with `pytest`:

```bash
pytest -q -m 'not live'   # offline suite
pytest -q -m live         # live suite (needs the provider key in the environment)
```

The suite is layered like a pyramid:

- **Unit** — chunker (overlap, heading splits), query builder (surfaces the
  success event), prompt assembler, output-schema validation, offense parsing of
  partial input, store/embedder, and **LLM provider routing** (which backend and
  default model each `LLM_PROVIDER` selects, and the missing-key error path).
- **Integration (LLM mocked)** — the full pipeline with a stubbed LLM; asserts
  orchestration, retrieval wiring, the bounded retry (recovers once, then fails
  loudly), and the golden case (`TP`/`High`). Deterministic, no network.
- **Live (key-gated)** — two assertions against the real LLM, proving the
  pipeline *discriminates* rather than rubber-stamping `TP`:
  1. the golden offense yields `TP`/`High`;
  2. a textbook false positive — an internal, documented vulnerability scanner
     generating only failed auths against a non-critical host — yields `FP`.

Two properties worth calling out:

- **The offline suite is hermetic.** Unit tests construct settings with the
  dotenv file disabled, so they pass identically on any machine regardless of a
  local `.env`. The offline suite never touches the network and needs no key.
- **Live tests are skipped, not failed, without a key.** They run only when the
  selected `LLM_PROVIDER`'s key is present in the environment; `make live` and
  `make demo` load it from `.env` for you.

---

## Design notes

- **Provider-agnostic seams.** The LLM and embedder sit behind thin interfaces
  (`LLMClient`, `Embedder`). Provider SDKs are imported lazily inside the backend
  constructors, so pipeline logic has no SDK imports and tests inject fakes. The
  LLM backend supports Anthropic/Claude, OpenAI, and DeepSeek (the latter two
  share one OpenAI-compatible client); adding a provider is a small, contained
  change.
- **Structured output via tool-use.** The model is steered to a single
  `submit_triage` tool/function whose schema is the §5 contract — a *forced*
  named call for OpenAI/Anthropic, `tool_choice="auto"` (with a content fallback)
  for DeepSeek thinking models, which reject a forced choice. The result is
  validated with pydantic; one bounded retry on schema-invalid output, then fail
  loudly (SPEC §7.5).
- **Validation at the boundaries.** The offense is parsed into a typed model on
  input (tolerant of missing optional fields; only an empty object is rejected);
  the result is validated against the §5 schema on output.
- **The decision signal.** The playbook escalates to INCIDENT on any of three
  triggers — a successful auth during the burst, an unexplained external source,
  or a critical production target. `build_query` and `build_prompt` surface the
  `event_outcome: "success"` event explicitly because it's the strongest of the
  three and the one easiest to miss. The golden case (`TP`/`High`) is treated as
  a regression gate.
- **In-memory cosine store.** ~16 chunks for this KB; numpy cosine over an
  in-process index — zero infra, satisfies "no DB", rebuilt from `kb/` each
  start.
- **Embeddings choice.** The KB documents are in **Russian** while the offense
  and query are English, so cross-lingual retrieval matters — OpenAI's hosted
  `text-embedding-3-small` handles it well and avoids a heavy `torch` dependency.
  The offline test suite injects a deterministic in-memory fake embedder instead,
  so unit and integration tests stay hermetic with no key or network. The seam
  makes swapping in another hosted embeddings provider trivial.

---

## Future work & improvements

This submission is deliberately bounded to SPEC §2 (see [Scope](#scope)) — small,
hermetic, and reviewable. This section is the other half of that discipline: how
I'd grow it into a production triage aid, and a record of the trade-offs I
*consciously* deferred rather than missed. The seams that make the current code
testable (the `LLMClient`, `Embedder`, and `VectorStore` interfaces) are the same
ones that make most of this a contained change rather than a rewrite.

**What I'd prioritize first** — ordered by return on effort:

1. **An evaluation harness + labeled set.** You can't improve what you can't
   measure; almost everything below rides on this. The golden test and the eight
   fixtures are the seed.
2. **Hybrid retrieval (dense + BM25).** The highest-leverage *quality* fix given
   this corpus's RU-KB / EN-query + IOC-literal mix.
3. **An HTTP interface.** The change that turns a CLI demo into something a SOC
   can actually wire into a SIEM/SOAR pipeline.

### Retrieval quality

- **Hybrid lexical + dense retrieval.** Add BM25 beside the cosine search and
  fuse with reciprocal-rank fusion. Dense carries the cross-lingual/semantic
  match (Russian KB ↔ English query); BM25 nails exact IOC literals — IPs,
  hostnames, usernames, ports — that an embedder can blur together. Isolated to
  the retrieval module by the existing seams. *Deferred deliberately, not
  overlooked:* on **this** KB the lexical half has little to bite on — none of the
  offense's IOC literals appear in the KB and ~82% of it is Cyrillic — so without
  the eval harness above to catch a regression it would add machinery (and noise
  risk) for no measured gain. It earns its place once the KB carries IOC lists or
  English content.
- **Cross-encoder re-ranking.** Re-score the top-k with a re-ranker before prompt
  assembly — a cheap precision win once the KB grows and top-k gets noisier.
- **Scale-out vector store.** Swap the in-memory numpy index for FAISS / pgvector
  / Chroma when the KB outgrows a brute-force scan. Only the `VectorStore`
  implementation changes; everything upstream stays put.
- **Structure-aware chunking + metadata filters.** Per-chunk metadata
  (`doc_type`, severity threshold, asset class) so retrieval can *filter* as well
  as rank — e.g. restrict to playbooks for an escalation question.

### Evaluation & reliability

- **A real eval harness.** Grow the fixtures into a labeled corpus and track
  precision/recall on TP vs FP separately — a missed true positive and a false
  escalation have very different costs — plus confidence calibration, gated in CI
  as a regression suite.
- **Confidence calibration.** The provider split on the borderline fixture
  (`ambiguous_external_no_success`) shows confidence is the soft spot. Measure it
  against labels; consider self-consistency (sample N, majority vote) for the gray
  zone, where it matters most.
- **Adversarial fixtures.** Red-team offenses — prompt-injection in offense
  fields, near-miss false positives, malformed input — to probe robustness rather
  than only the happy path.

### Productization (beyond the CLI)

- **HTTP / service interface.** A thin FastAPI wrapper so a SIEM/SOAR can POST an
  offense and receive the AI-summary — the natural integration point. (Out of
  SPEC §3 today, which is why it isn't here.)
- **Batch triage.** Process a queue of offenses concurrently; the pure core
  parallelizes cleanly.
- **Observability.** Structured logs, per-stage latency, token/cost metrics, and
  trace IDs — table stakes for anything analysts depend on, and the basis for
  spotting drift.
- **Embedding cache.** Cache KB embeddings keyed by content hash so an unchanged
  KB isn't re-embedded on every startup.

### Knowledge base & threat intel

- **Live threat intel.** Replace the static `tor_exit_nodes.md` with a refreshed
  feed (Tor exit list, IOC feeds) behind the same retrieval seam — SPEC keeps this
  as a KB doc *by design*; this is how it'd become real.
- **KB lifecycle.** Versioning + hot-reload so playbook edits land without a
  restart, with provenance recording which KB version produced a given verdict.
- **Analyst feedback loop.** Capture accept/override decisions to surface stale
  playbooks and build a few-shot / fine-tuning signal over time — the path from
  decision-support toward measurable accuracy gains.

### Safety & robustness

- **Prompt-injection hardening.** Treat both KB and offense text as untrusted;
  keep instructions structurally separate from data and test for injection
  explicitly.
- **Secret / PII handling.** Redact sensitive fields before they reach a hosted
  provider, and document data handling for SOC contexts.
- **Provider resilience.** Backoff/retry on rate limits and transient API errors,
  with a clear degraded-mode message rather than a silent failure.

---

## Project layout

```
triage_scribe/
  config.py          # env-driven settings (the only place keys are read)
  models.py          # Offense + TriageResult models, §5 schema
  ingest/
    loader.py        # read KB files, attach {source, doc_type}
    chunker.py       # markdown-heading-aware / paragraph chunking with overlap
    embedder.py      # Embedder protocol + OpenAI backend (+ a deterministic fake for tests)
    store.py         # in-memory cosine vector store
  retrieval.py       # build_query (surfaces the success event) + retrieve
  prompt.py          # system + user prompt assembly
  llm.py             # LLMClient protocol + Anthropic + OpenAI-compatible (OpenAI/DeepSeek) backends
  service.py         # ingest-once + summarize(offense), validate + retry
  cli.py             # entrypoint: offense JSON -> result JSON
tests/               # unit + mocked-integration (offline) + key-gated live
kb/                  # 5 KB docs + the Offense sample fixture (excluded from ingest)
Makefile             # install / test / cov / golden / run / live / demo / docker-*
Dockerfile           # container image: CLI + kb/ baked in, non-root, config at run time
docker-compose.yml   # ergonomic `docker compose run` wiring .env
.dockerignore        # keeps the build context lean and .env/secrets out of the image
```

---

## Scope

Implements SPEC §2 and nothing more. Out of scope (SPEC §3): no UI, no DB /
persistence beyond the in-process store, no auth, no multi-offense batch, no
runtime threat-intel calls (Tor/threat-intel knowledge is supplied as KB docs).

The [Docker](#run-with-docker) image is a convenience *packaging* of the same
CLI — it makes the tool runnable without a local Python setup, but it is not a
deployment pipeline, a hosted service, or infra-as-code (which SPEC §3 lists as
non-goals). There is still no HTTP endpoint, no orchestration, and no persistence;
the container runs one offense and exits.
