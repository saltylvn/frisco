"""Postgres connection and the plain-SQL migration runner (one command)."""

import os
import sys
from collections.abc import Sequence
from pathlib import Path

import psycopg

DATABASE_URL_ENV = "FRISCO_DATABASE_URL"
DEFAULT_MIGRATIONS = Path(__file__).resolve().parents[3] / "migrations"
_LOCK_KEY = 7_250_001  # arbitrary constant: one migrator at a time


class MissingDatabaseUrl(RuntimeError):
    """The connection string env var is not set. Never includes the value."""


def database_url() -> str:
    url = os.environ.get(DATABASE_URL_ENV)
    if not url:
        raise MissingDatabaseUrl(f"{DATABASE_URL_ENV} is not set")
    return url


def connect(url: str | None = None) -> psycopg.Connection:
    return psycopg.connect(url or database_url())


def migrate(conn: psycopg.Connection, directory: Path = DEFAULT_MIGRATIONS) -> list[str]:
    """Apply each unapplied `*.sql` file in name order, once. Returns names applied."""
    applied: list[str] = []
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(directory.glob("*.sql")):
            if path.name in done:
                continue
            conn.execute(path.read_text())  # type: ignore[arg-type]
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            applied.append(path.name)
    return applied


def main(argv: Sequence[str] | None = None) -> int:
    """`python -m frisco.adapters.db`: apply migrations to $FRISCO_DATABASE_URL."""
    del argv
    try:
        with connect() as conn:
            applied = migrate(conn)
    except MissingDatabaseUrl as exc:
        print(f"frisco migrate: {exc}", file=sys.stderr)
        return 2
    print(f"frisco migrate: applied {len(applied)} migration(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
