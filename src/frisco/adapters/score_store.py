"""Postgres implementation of the score stage's store: thin wrappers over the repository."""

from datetime import date
from typing import Any

import psycopg

from frisco.adapters import repository as repo
from frisco.stages.score import Usage


class PostgresScoreStore:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def get_transcript(self, call_id: str) -> dict[str, Any] | None:
        return repo.get_transcript(self._conn, call_id)

    def get_call_date(self, call_id: str) -> date | None:
        return repo.get_call_date(self._conn, call_id)

    def usage_today(self) -> Usage:
        """Model calls and tokens since 00:00 UTC, read from the trace table."""
        row = self._conn.execute(
            "SELECT count(*), coalesce(sum(tokens), 0) FROM trace"
            " WHERE step = 'model'"
            " AND created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
        ).fetchone()
        return Usage(int(row[0]), int(row[1]))  # type: ignore[index]

    def insert_score(self, call_id: str, scorer: str, body: dict[str, Any]) -> bool:
        return repo.insert_score(self._conn, call_id, scorer, body)

    def insert_proposal(self, call_id: str, body: dict[str, Any]) -> bool:
        return repo.insert_proposal(self._conn, call_id, body)

    def insert_payload(self, call_id: str, body: dict[str, Any]) -> bool:
        return repo.insert_payload(self._conn, call_id, body)

    def record_trace(self, **kwargs: Any) -> None:
        repo.record_trace(self._conn, **kwargs)
