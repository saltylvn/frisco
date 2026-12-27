.PHONY: check lint test test-slow fmt migrate up down images e2e

check: lint test

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest -v -rs

# Golden call 1 through real faster-whisper; needs the model.
test-slow:
	uv run --group whisper pytest -m slow -v -s -rs

fmt:
	uv run ruff check --fix .
	uv run ruff format .

migrate:
	uv run python -m frisco.adapters.db

# The whole pipeline in Docker Compose; needs the variables named in docker-compose.yml.
up:
	docker compose up -d

down:
	docker compose down

# The whole pipeline on golden call 1, in its own Compose project (frisco-e2e), then removed.
e2e:
	FRISCO_E2E=1 uv run pytest tests/e2e -v -s --tb=short --assert=plain

# Both images, built locally and never pushed.
images:
	docker build -t frisco .
	docker build -f Dockerfile.transcriber -t frisco-transcriber .
