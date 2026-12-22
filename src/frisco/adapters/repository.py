"""Repository functions. Every insert is idempotent: insert-if-absent keyed by call id
(one row per call per stage table). Each returns True if it wrote a row, False if the
row already existed (a redelivery)."""

from typing import Any

import psycopg
from psycopg.types.json import Jsonb

MAX_ERROR_SUMMARY = 200


def _inserted(conn: psycopg.Connection, sql: str, params: tuple[Any, ...]) -> bool:
    return conn.execute(sql, params).rowcount == 1  # type: ignore[arg-type]


def insert_call(conn: psycopg.Connection, call_id: str, audio_key: str) -> bool:
    return _inserted(
        conn,
        "INSERT INTO calls (call_id, audio_key) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (call_id, audio_key),
    )


def insert_transcript(conn: psycopg.Connection, call_id: str, body: dict[str, Any]) -> bool:
    return _inserted(
        conn,
        "INSERT INTO transcripts (call_id, body) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (call_id, Jsonb(body)),
    )


def insert_score(conn: psycopg.Connection, call_id: str, scorer: str, body: dict[str, Any]) -> bool:
    return _inserted(
        conn,
        "INSERT INTO scores (call_id, scorer, body) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (call_id, scorer, Jsonb(body)),
    )


def insert_proposal(conn: psycopg.Connection, call_id: str, body: dict[str, Any]) -> bool:
    return _inserted(
        conn,
        "INSERT INTO proposals (call_id, body) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (call_id, Jsonb(body)),
    )


def get_transcript(conn: psycopg.Connection, call_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT body FROM transcripts WHERE call_id = %s", (call_id,)).fetchone()
    return row[0] if row else None


def record_trace(
    conn: psycopg.Connection,
    *,
    run_id: str,
    step: str,
    status: str,
    duration_ms: int,
    call_id: str | None = None,
    tokens: int | None = None,
    dropped: int | None = None,
    error: BaseException | None = None,
) -> None:
    """One trace row per step. Takes the exception, stores only its type name, so a
    message that quotes transcript text can never reach the table. `dropped` is a count."""
    summary = type(error).__name__[:MAX_ERROR_SUMMARY] if error is not None else None
    conn.execute(
        "INSERT INTO trace"
        " (run_id, call_id, step, status, duration_ms, tokens, dropped_items, error_summary)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (run_id, call_id, step, status, duration_ms, tokens, dropped, summary),
    )


def get_audio_key(conn: psycopg.Connection, call_id: str) -> str | None:
    row = conn.execute("SELECT audio_key FROM calls WHERE call_id = %s", (call_id,)).fetchone()
    return row[0] if row else None


class PostgresTranscriptStore:
    """Adapter for the transcribe stage's TranscriptStore port. Commits each write."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def get_audio_key(self, call_id: str) -> str | None:
        return get_audio_key(self._conn, call_id)

    def has_transcript(self, call_id: str) -> bool:
        return get_transcript(self._conn, call_id) is not None

    def save_transcript(self, call_id: str, body: dict[str, Any]) -> bool:
        with self._conn.transaction():
            return insert_transcript(self._conn, call_id, body)
