# Triage Scribe — Technical Specification

> AI-assisted first-pass triage for SOC offenses.
> This document details *only* what the assignment requires. Nothing is added
> beyond the stated scope; "optional" items are explicitly marked and map back
> to a requirement.

---

## 1. Goal

Given a single SIEM **offense** (alert) as JSON, produce a structured,
analyst-ready **AI-summary** by retrieving relevant knowledge-base context and
calling an LLM.

The service automates the *first step* of triage. The analyst still makes the
final decision; the output is decision-support, not an action.

---

## 2. Functional requirements (from the assignment)

The service must:

1. **Accept** a JSON offense object as input.
2. **Ingest** the knowledge-base documents at startup: load → chunk → embed →
   store in a vector store. The store is populated from the provided files, **not
   hardcoded**.
3. **Retrieve** the most relevant KB chunks via semantic search, using the
   offense context as the query.
4. **Assemble** a prompt from the offense data + retrieved KB chunks.
5. **Call an LLM** and return a **structured** response containing exactly:
   - `summary` — human-readable description of what happened.
   - `classification` — most likely class, **FP** or **TP**, with a short
     justification.
   - `recommended_action` — recommended analyst action and/or a reference to the
     relevant playbook.
   - `confidence` — `High` / `Medium` / `Low` (or a percentage).

Choice of LLM, libraries, and helper tools is left to the implementer.

---

## 3. Non-goals (explicitly out of scope)

Per the assignment ("не нужно усложнять"):

- No UI.
- No database / persistence layer beyond the in-process vector store.
- No authentication / authorization.
- No deployment pipeline, containers, or infra-as-code.
- No multi-offense batch pipeline, no streaming ingestion, no SIEM integration.
- No fine-tuning, no agentic tool-calling loops, no external threat-intel API
  calls at runtime (the Tor/threat-intel knowledge is supplied as KB docs).

If a feature is not needed to satisfy Section 2, it is out of scope.

---

## 4. Inputs

### 4.1 Offense JSON

A single object matching the provided sample (`Offense`). Relevant fields the
service consumes when building the retrieval query and the prompt:

| Field | Use |
|---|---|
| `description` | rule name, primary query signal |
| `offenseSource`, `attacker`, `attackerDescription` | source IP + rDNS (Tor hint) |
| `target`, `targetDescription`, `targetNetwork` | asset identity / criticality hint |
| `magnitude`, `credibility`, `severity`, `relevance` | offense weighting |
| `eventCount`, `categoryCount`, `formattedDuration` | scale of activity |
| `startTime`, `endTime` | timing |
| `top_events[]` | per-event detail: `username`, `event_outcome`, `destinationport`, `low_level_category`, `count` |

The single most decision-relevant signal in the sample data is the presence of an
**`event_outcome: "success"`** event amid many failures — the playbooks treat a
successful auth during a brute-force burst as an escalation trigger. The prompt
and retrieval query must surface this.

The parser must tolerate missing optional fields; only an empty/invalid object is
rejected.

### 4.2 Knowledge base

The five provided documents, loaded from a configurable directory at startup:

- `brute_force_playbook.md` — SSH/RDP brute-force triage steps & FP/INCIDENT rules.
- `tor_exit_nodes.md` — Tor exit-node threat-intel indicators.
- `fp_patterns.txt` — known false-positive patterns for auth offenses.
- `asset_classification.md` — asset criticality + hostname naming heuristics.
- `Offense` — the sample offense (input fixture, **not** a KB doc; excluded from
  ingestion).

---

## 5. Output contract

A single structured object (JSON), schema-validated before return:

```jsonc
{
  "summary": "string — what happened, plain language",
  "classification": "TP" | "FP",
  "classification_rationale": "string — short justification",
  "recommended_action": "string — action and/or playbook reference",
  "confidence": "High" | "Medium" | "Low",   // OR an integer percent 0-100
  "retrieved_context": [                       // optional, for transparency
    { "source": "brute_force_playbook.md", "score": 0.82 }
  ]
}
```

- `classification` is constrained to the two allowed labels.
- `confidence` uses the categorical scale by default; percentage is an allowed
  alternative per the assignment.
- `retrieved_context` is optional provenance — it satisfies no new requirement,
  only makes retrieval auditable. Include it; it is cheap and aids review.

---

## 6. Pipeline / architecture

A linear pipeline, one module per stage. No framework lock-in required.

```
offense.json
   │
   ▼
[1] ingest (startup, once)        KB dir → loader → chunker → embedder → vector store
   │
   ▼
[2] build_query(offense)          offense → compact natural-language query string
   │
   ▼
[3] retrieve(query, k)            vector store → top-k chunks (+ scores, sources)
   │
   ▼
[4] build_prompt(offense, chunks) system + user prompt with offense + context
   │
   ▼
[5] llm.summarize(prompt)         LLM call → structured object (schema-enforced)
   │
   ▼
result (validated)
```

### Module layout (suggested, minimal)

```
triage_scribe/
  __init__.py
  config.py          # env-driven settings (model ids, kb dir, k, chunk sizes)
  models.py          # Offense, TriageResult dataclasses / pydantic models
  ingest/
    loader.py        # read KB files, attach source metadata
    chunker.py       # split docs into overlapping chunks
    embedder.py      # text -> vector
    store.py         # vector store (add, search)
  retrieval.py       # build_query + retrieve
  prompt.py          # build_prompt (system + user templates)
  llm.py             # provider client + structured-output enforcement
  service.py         # orchestrates ingest-once + summarize(offense)
  cli.py             # entrypoint: read offense json -> print result json
tests/
  ...
kb/                  # the 5 provided docs (Offense kept as a fixture)
```

---

## 7. Stage details

### 7.1 Ingestion (startup, populate vector store)

- Load each KB file; attach metadata `{source, doc_type}`.
- **Chunking:** size ~500–800 tokens (or ~800–1200 chars) with ~15% overlap.
  Markdown-aware splitting on headings (`#`/`##`) is preferred so a playbook
  section stays intact; `.txt` falls back to paragraph/size splitting.
- **Embedding:** batch-embed all chunks.
- **Store:** keep vectors + chunk text + metadata in an in-memory index.
- Idempotent and built once per process start. **No hardcoded vectors or
  pre-baked index files** — the store is built from the source docs each start.

### 7.2 Query construction

Compress the offense into a focused query string emphasizing the signals the KB
is organized around: rule/description, source IP + rDNS, destination port,
targeted usernames, and the **presence of any successful authentication**, plus
target host/network. This is what makes retrieval pull the brute-force playbook,
the Tor note, and the FP-patterns doc.

### 7.3 Retrieval

- Cosine similarity, top-`k` (default `k = 4`, configurable).
- Return chunk text + `source` + score; dedupe near-identical chunks.

### 7.4 Prompt assembly

- **System prompt:** role = SOC L1 triage assistant; rules = base the
  classification and action only on the offense + provided context; if a
  successful auth occurred during a brute-force burst, follow the playbook's
  escalation guidance; do not invent IOCs or external facts; output must conform
  to the schema.
- **User prompt:** the offense (relevant fields, including `top_events`) + the
  retrieved KB chunks, each labeled with its `source` so the model can cite the
  playbook in `recommended_action`.

### 7.5 LLM call + structured output

- Single completion call.
- Enforce the Section 5 schema via the provider's structured-output / tool-use /
  JSON-schema mechanism; on schema-invalid output, one bounded retry, then fail
  with a clear error.
- LLM and embedding providers are configurable via env (no secrets in code).

---

## 8. Recommended stack (implementer's choice — defaults)

These are concrete defaults, not new requirements. Any equivalent is acceptable.

| Concern | Default | Rationale |
|---|---|---|
| Language | Python 3.10+ | required |
| LLM | Anthropic Claude (latest, e.g. `claude-sonnet-4-6`) via official SDK | strong structured output; configurable |
| Structured output | tool-use / JSON-schema enforcement | guarantees the contract |
| Embeddings | local `sentence-transformers` (`all-MiniLM-L6-v2`) | runs offline, no extra API key; swappable for a hosted embeddings API |
| Vector store | FAISS in-memory (or numpy cosine for ≤ few hundred chunks) | zero infra, fits "no DB" |
| Models / validation | `pydantic` | input + output validation |
| Entrypoint | CLI (`python -m triage_scribe.cli offense.json`) | no UI; reads JSON, prints JSON |
| Config | `pydantic-settings` / env vars + `.env.example` | no secrets in repo |
| Tests | `pytest` | see Section 9 |

> If a hosted embeddings provider is chosen instead of local, document the extra
> API key in `.env.example`. The local default keeps the project runnable with a
> single LLM key.

A thin single-endpoint HTTP wrapper (one `POST /summarize`) is *permitted* but
**not required**; the CLI fully satisfies "service" for this scope. Do not add
it unless time remains.

---

## 9. Testing & acceptance

### Golden case (derived from the provided `Offense`)

The sample offense is a textbook escalation: external **Tor exit node**
(`185.220.101.47`, rDNS `tor-exit-node-fra...`) brute-forcing SSH (port 22) with
generic usernames (`root`, `admin`) against a **critical production auth server**
(`auth-server-prod-01`, `PROD_SERVERS`), and **one successful authentication**
(`deploy-svc`, `event_outcome: success`).

Expected AI-summary:
- `classification` = **TP**.
- `classification_rationale` references the successful auth + Tor source +
  critical prod target (the playbook's INCIDENT triggers).
- `recommended_action` references the brute-force playbook and account review for
  `deploy-svc`.
- `confidence` = **High**.

### Test layers

- **Unit:** chunker (overlap, heading splits), query builder (surfaces the
  success event), prompt assembler, output schema validation, offense parsing of
  partial input.
- **Integration (LLM mocked):** full pipeline with a stubbed LLM returning a
  fixed structured object → asserts orchestration, retrieval wiring, and
  validation. Deterministic, no network.
- **Live smoke (optional, key-gated):** run the golden case against the real LLM
  and assert `classification == "TP"` and `confidence == "High"`. Skipped when no
  API key is present.

### Definition of done

- `pip install -e .` (or `requirements.txt`) then a single documented command
  ingests the KB and produces a valid AI-summary for the sample offense.
- Vector store is built from `kb/` at startup; no hardcoded knowledge in code.
- Output always validates against the Section 5 schema.
- README: setup, env vars, run command, design notes, the golden example.
- Unit + mocked-integration tests pass offline (no API key needed).

---

## 10. Configuration (env)

```
ANTHROPIC_API_KEY=          # or chosen LLM provider key
LLM_MODEL=claude-sonnet-4-6
EMBEDDING_MODEL=all-MiniLM-L6-v2
KB_DIR=./kb
RETRIEVAL_K=4
CHUNK_SIZE=800
CHUNK_OVERLAP=120
```

Provide `.env.example`; never commit real keys.

---

## 11. Deliverable

Private Git repo (or ZIP) containing: source, `kb/`, tests, `README.md`,
`.env.example`, dependency manifest. Runnable end-to-end on the sample offense
with one LLM API key. Deadline: 3 calendar days from receipt.
