.PHONY: check lint test fmt migrate

check: lint test

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest -v -rs

fmt:
	uv run ruff check --fix .
	uv run ruff format .

migrate:
	uv run python -m frisco.adapters.db
