# Triage Scribe — container image for the triage CLI.
#
# The image bakes in the application and the kb/ knowledge base and exposes the
# CLI as its entrypoint. Configuration (provider, model, keys) is supplied at
# RUN time via environment variables — secrets are NEVER baked into the image
# (.env is excluded by .dockerignore).
#
#   docker build -t triage-scribe .
#   docker run --rm --env-file .env triage-scribe                  # bundled sample offense
#   docker run --rm --env-file .env \
#       -v "$PWD/my-offense.json:/data/offense.json:ro" \
#       triage-scribe /data/offense.json                           # your own offense

FROM python:3.12-slim

# Predictable, quiet Python; no .pyc clutter baked into the layer.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install the package and its runtime dependencies (declared in pyproject; the
# dev/test extras are deliberately excluded). A BuildKit cache mount keeps pip
# fast across rebuilds without bloating the final image.
COPY pyproject.toml ./
COPY triage_scribe/ ./triage_scribe/
COPY kb/ ./kb/
RUN --mount=type=cache,target=/root/.cache/pip pip install .

# Drop privileges: run as a non-root user that owns the app directory.
RUN useradd --create-home --uid 1000 scribe && chown -R scribe:scribe /app
USER scribe

# Container default: the offline embedder, so the image runs with just an LLM
# provider key (no separate embeddings key). Override with -e EMBEDDING_BACKEND=openai
# (and OPENAI_API_KEY) for hosted, multilingual retrieval. KB_DIR is pinned to
# the baked-in copy so the CLI works regardless of the caller's working dir.
ENV EMBEDDING_BACKEND=hash \
    KB_DIR=/app/kb

# The CLI reads an offense JSON path and prints the validated AI-summary as JSON.
ENTRYPOINT ["python", "-m", "triage_scribe.cli"]
CMD ["kb/Offense"]
