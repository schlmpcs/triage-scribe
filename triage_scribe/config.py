"""Environment-driven settings. The only place secrets/keys are read.

All values come from the environment (or a local ``.env``); nothing is
hardcoded. Field names map case-insensitively to the env var names documented
in ``.env.example`` (e.g. ``llm_model`` <- ``LLM_MODEL``).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the pipeline."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- LLM ---
    # Supported values: "anthropic" / "claude", "openai", "deepseek".
    llm_provider: str = "anthropic"
    # If unset or blank, the provider backend chooses a provider-specific default.
    llm_model: str | None = None
    llm_max_tokens: int = 2048
    # 0.0 keeps the LLM deterministic on identical input (same offense -> same
    # output); raise it only if more varied wording is wanted.
    llm_temperature: float = 0.0
    anthropic_api_key: str | None = None
    deepseek_api_key: str | None = None
    deepseek_base_url: str = "https://api.deepseek.com"

    # --- Embeddings ---
    # "openai" -> hosted text-embedding-3-small (multilingual; default).
    # "hash"   -> deterministic, offline, dependency-free fallback (used in tests).
    embedding_backend: str = "openai"
    embedding_model: str = "text-embedding-3-small"
    # Used by both the OpenAI LLM provider and OpenAI embeddings.
    openai_api_key: str | None = None

    # --- Knowledge base ---
    kb_dir: Path = Path("./kb")
    # The sample offense lives in the KB dir as a fixture; never ingest it.
    offense_filename: str = "Offense"

    # --- Retrieval / chunking ---
    retrieval_k: int = 4
    chunk_size: int = 800  # characters
    chunk_overlap: int = 120  # characters (~15% of chunk_size)


@lru_cache
def get_settings() -> Settings:
    """Return process-wide settings (cached)."""
    return Settings()
