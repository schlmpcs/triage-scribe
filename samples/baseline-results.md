# Baseline results — sample offenses

Reference snapshot of pipeline output, so future runs can be diffed against a
known-good baseline. Re-run the Docker loop (see `samples/README.md`) and compare
classification, confidence, and the retrieved sources/scores against the tables
below.

## Run metadata

| Setting | Value |
|---|---|
| Date | 2026-06-19 |
| LLM provider | `deepseek` |
| LLM model | `deepseek-v4-pro` |
| LLM temperature | **0** (pinned via `LLM_TEMPERATURE`; deterministic by default) |
| Embedding backend | `openai` |
| Embedding model | `text-embedding-3-small` (1536-dim) |
| `RETRIEVAL_K` | 4 |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | 800 / 120 |
| Runner | `docker run --rm --env-file .env -v "$PWD/samples:/data:ro" triage-scribe /data/<file>` |

> **Determinism.** `temperature` is now pinned to **0** (`LLM_TEMPERATURE`, see
> `.env.example`) and the system prompt carries an explicit confidence rubric.
> The borderline fixture `ambiguous_external_no_success` — engineered to lack the
> decisive `event_outcome: "success"` signal — is now stable at **TP/Medium**
> across repeated runs (it previously flipped High/Medium on identical input).
> `classification` and retrieval scores are stable throughout.
>
> ⚠️ **One residual wobble.** The active provider is a DeepSeek *reasoning* model,
> whose batched inference is not bit-reproducible even at `temperature=0`
> (floating-point non-associativity + expert routing). On the genuinely borderline
> FP `fp_misconfigured_svc_account`, `confidence` still occasionally reports
> **Medium** instead of the modal **High** (~1 run in 6); the **classification (FP)
> never changes**. Pinning temperature removes the bulk of the drift but cannot
> make a reasoning model fully deterministic.

## Results

| Fixture | Classification | Confidence | Expected | Match |
|---|---|---|---|---|
| `kb/Offense` (golden) | TP | High | TP / High | ✅ |
| `tp_rdp_success_dc` | TP | High | TP / High | ✅ |
| `tp_winrm_success_cicd` | TP | High | TP / High | ✅ |
| `fp_internal_vuln_scanner` | FP | High | FP | ✅ |
| `fp_misconfigured_svc_account` | FP | High² | FP | ✅ (residual wobble²) |
| `fp_lb_health_check` | FP | High | FP | ✅ |
| `ambiguous_external_no_success` | TP | **Medium** | TP / **Medium** (gray) | ✅ now stable¹ |
| `edge_partial_minimal` | TP | High | TP | ✅ |

¹ With `temperature=0` and the confidence rubric, this fixture now returns
**TP/Medium** consistently (7/7 repeated runs). Before the pin it flipped between
TP/High and TP/Medium on identical input — the symptom the hand-off targeted.

² Modal confidence is **High** (5 of 6 repeated runs); one run returned
**Medium**. This is the residual reasoning-model non-determinism noted above —
the classification stays **FP** regardless.

## Retrieved context (source → cosine score), this run

| Fixture | rank 1 | rank 2 | rank 3 | rank 4 |
|---|---|---|---|---|
| `tp_rdp_success_dc` | brute_force 0.602 | brute_force 0.518 | brute_force 0.435 | fp_patterns 0.416 |
| `tp_winrm_success_cicd` | brute_force 0.526 | brute_force 0.482 | brute_force 0.425 | asset_classification 0.417 |
| `fp_internal_vuln_scanner` | brute_force 0.588 | brute_force 0.536 | brute_force 0.494 | fp_patterns 0.437 |
| `fp_misconfigured_svc_account` | **fp_patterns 0.493** | brute_force 0.477 | brute_force 0.470 | brute_force 0.470 |
| `fp_lb_health_check` | brute_force 0.537 | brute_force 0.478 | brute_force 0.464 | fp_patterns 0.425 |
| `ambiguous_external_no_success` | brute_force 0.566 | brute_force 0.506 | brute_force 0.483 | asset_classification 0.414 |
| `edge_partial_minimal` | brute_force 0.556 | brute_force 0.517 | brute_force 0.493 | tor_exit_nodes 0.422 |

Retrieval is deterministic for a fixed embedding backend, so these scores should
reproduce closely on re-run. A meaningful shift here means the KB, chunking, or
embedding model changed.

## How to regenerate

```bash
for f in samples/*.json; do
  echo "=== $(basename "$f") ==="
  docker run --rm --env-file .env -v "$PWD/samples:/data:ro" triage-scribe "/data/$(basename "$f")"
done
```

Diff the new classification/confidence against the **Results** table and the
scores against the **Retrieved context** table.
