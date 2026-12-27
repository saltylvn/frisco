"""Repository functions. Every insert is idempotent: insert-if-absent keyed by call id
(one row per call per stage table). Each returns True if it wrote a row, False if the
row already existed (a redelivery)."""

from collections.abc import Callable
from datetime import date
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from frisco.stages.intake import CallRecord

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


def insert_payload(conn: psycopg.Connection, call_id: str, body: dict[str, Any]) -> bool:
    return _inserted(
        conn,
        "INSERT INTO slack_payloads (call_id, body) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (call_id, Jsonb(body)),
    )


def get_payload(conn: psycopg.Connection, call_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT body FROM slack_payloads WHERE call_id = %s", (call_id,)).fetchone()
    return row[0] if row else None


def get_transcript(conn: psycopg.Connection, call_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT body FROM transcripts WHERE call_id = %s", (call_id,)).fetchone()
    return row[0] if row else None


def is_score_published(conn: psycopg.Connection, call_id: str) -> bool:
    row = conn.execute(
        "SELECT score_published_at IS NOT NULL FROM transcripts WHERE call_id = %s", (call_id,)
    ).fetchone()
    return bool(row and row[0])


def mark_score_published(conn: psycopg.Connection, call_id: str) -> None:
    conn.execute(
        "UPDATE transcripts SET score_published_at = coalesce(score_published_at, now())"
        " WHERE call_id = %s",
        (call_id,),
    )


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


def get_call_date(conn: psycopg.Connection, call_id: str) -> date | None:
    row = conn.execute("SELECT call_date FROM calls WHERE call_id = %s", (call_id,)).fetchone()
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

    def score_published(self, call_id: str) -> bool:
        return is_score_published(self._conn, call_id)

    def mark_score_published(self, call_id: str) -> None:
        mark_score_published(self._conn, call_id)  # the worker's connection autocommits


class PostgresIntakeStore:
    """Adapter for the intake stage's CallStore port. `connect` opens one short-lived
    connection per call; each method commits before it returns."""

    def __init__(self, connect: Callable[[], psycopg.Connection]) -> None:
        self._connect = connect

    def find(self, deal_id: str, content_hash: str) -> CallRecord | None:
        with self._connect() as conn:
            return self._select(conn, deal_id, content_hash)

    def create(
        self,
        call_id: str,
        audio_key: str,
        deal_id: str,
        content_hash: str,
        call_date: date | None,
    ) -> CallRecord:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO calls (call_id, audio_key, deal_id, content_hash, call_date)"
                " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (deal_id, content_hash) DO NOTHING",
                (call_id, audio_key, deal_id, content_hash, call_date),
            )
            record = self._select(conn, deal_id, content_hash)
        if record is None:  # unreachable: the insert or its twin made the row
            raise RuntimeError("call row missing after insert")
        return record

    def mark_published(self, call_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE calls SET published_at = coalesce(published_at, now()) WHERE call_id = %s",
                (call_id,),
            )

    @staticmethod
    def _select(conn: psycopg.Connection, deal_id: str, content_hash: str) -> CallRecord | None:
        row = conn.execute(
            "SELECT call_id, published_at IS NOT NULL, call_date FROM calls"
            " WHERE deal_id = %s AND content_hash = %s",
            (deal_id, content_hash),
        ).fetchone()
        return CallRecord(call_id=row[0], published=row[1], call_date=row[2]) if row else None
