.PHONY: check lint test test-slow fmt migrate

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
