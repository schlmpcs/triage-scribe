# Triage Scribe — one-command demo and the targets it is built from.
#
#   make demo     the whole story: offline suite + coverage + golden gate + a
#                 real end-to-end run (live parts run only if a provider key is
#                 present in .env; otherwise they are clearly announced as
#                 skipped).
#
# Live/CLI targets load a local .env (LLM_PROVIDER + its key) into the
# environment first. Offline targets never read .env — they stay hermetic and
# deterministic on any machine.
#
# Individual targets are runnable on their own (see `make help`).

PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,$(shell command -v python3 || command -v python))
PYTEST ?= $(PY) -m pytest
CLI ?= $(PY) -m triage_scribe.cli
IMAGE ?= triage-scribe:latest
# Source a local .env into the shell, if present (for live/CLI targets only).
LOAD_ENV = if [ -f .env ]; then set -a; . ./.env; set +a; fi
# Default embedder for the CLI when .env doesn't set one: offline, no extra key.
export EMBEDDING_BACKEND ?= hash

.DEFAULT_GOAL := help

.PHONY: help install test cov golden run live demo docker-build docker-run

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

install: ## Install the package + dev tooling (editable)
	$(PY) -m pip install -e ".[dev]"

test: ## Offline suite — deterministic, no API key, never touches the network
	$(PYTEST) -q -m 'not live'

cov: ## Offline suite with a coverage report
	$(PYTEST) -m 'not live' --cov=triage_scribe --cov-report=term-missing

golden: ## The regression gate in isolation: TP/High + the bounded retry
	$(PYTEST) -v -m 'not live' -k 'golden or retry'

run: ## End-to-end on the sample offense (loads .env; needs a provider key)
	@$(LOAD_ENV); $(CLI) kb/Offense

live: ## Live tests against the real LLM (loads .env; skipped without a key)
	@$(LOAD_ENV); $(PYTEST) -v -m live

docker-build: ## Build the container image (tag: triage-scribe:latest)
	docker build -t $(IMAGE) .

docker-run: ## Run the containerized CLI on the sample offense (passes .env if present)
	docker run --rm $(if $(wildcard .env),--env-file .env,) $(IMAGE)

demo: ## The full narrated story (offline always; live if a key is present)
	@printf '\n\033[1m== 1/4  Offline suite — no key, no network ==\033[0m\n'
	@$(PYTEST) -q -m 'not live'
	@printf '\n\033[1m== 2/4  Coverage ==\033[0m\n'
	@$(PYTEST) -q -m 'not live' --cov=triage_scribe --cov-report=term-missing
	@printf '\n\033[1m== 3/4  Regression gate: golden TP/High + bounded retry ==\033[0m\n'
	@$(PYTEST) -q -k 'golden or retry' -m 'not live'
	@printf '\n\033[1m== 4/4  The real thing ==\033[0m\n'
	@$(LOAD_ENV); \
	if [ -n "$$ANTHROPIC_API_KEY$$OPENAI_API_KEY$$DEEPSEEK_API_KEY" ]; then \
		printf '\033[36m-- live: golden TP/High + textbook-FP discrimination, real LLM --\033[0m\n'; \
		$(PYTEST) -q -m live; \
		printf '\n\033[36m-- end-to-end CLI on the sample offense --\033[0m\n'; \
		$(CLI) kb/Offense; \
	else \
		printf '\033[33mNo provider key in .env — skipping the live LLM run.\033[0m\n'; \
		printf 'Set LLM_PROVIDER + its key in .env and re-run `make demo`.\n'; \
	fi
	@printf '\n\033[1;32mdemo complete.\033[0m\n'
