.PHONY: check lint test test-slow fmt migrate up down images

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

# Both images, built locally and never pushed.
images:
	docker build -t frisco .
	docker build -f Dockerfile.transcriber -t frisco-transcriber .
