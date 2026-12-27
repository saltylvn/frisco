from datetime import date
from pathlib import Path

import psycopg

from frisco.adapters import repository as repo
from frisco.adapters.db import migrate

SECRET_TEXT = "ZEBRA-QUOKKA-we need the budget approved by Friday"


def _count(conn: psycopg.Connection, table: str) -> int:
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # type: ignore[arg-type,index]


def test_migrations_create_the_tables_and_rerun_is_a_no_op(conn):
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
    }
    assert {"calls", "transcripts", "scores", "proposals", "trace"} <= tables
    assert migrate(conn) == []


def test_inserts_are_idempotent(conn):
    assert repo.insert_call(conn, "c1", "calls/c1.wav") is True
    assert repo.insert_call(conn, "c1", "calls/c1.wav") is False
    assert repo.insert_transcript(conn, "c1", {"turns": []}) is True
    assert repo.insert_transcript(conn, "c1", {"turns": ["changed"]}) is False
    assert repo.insert_score(conn, "c1", "rules", {"s": 1}) is True
    assert repo.insert_score(conn, "c1", "rules", {"s": 2}) is False
    assert repo.insert_proposal(conn, "c1", {"p": 1}) is True
    assert repo.insert_proposal(conn, "c1", {"p": 2}) is False
    for table in ("calls", "transcripts", "scores", "proposals"):
        assert _count(conn, table) == 1
    assert repo.get_transcript(conn, "c1") == {"turns": []}  # first write wins


def test_trace_row_per_step_has_the_expected_fields(conn):
    repo.record_trace(conn, run_id="r1", step="transcribe", status="ok", duration_ms=12, tokens=0)
    repo.record_trace(
        conn, run_id="r1", step="score", status="error", duration_ms=5, error=ValueError("x")
    )
    rows = conn.execute(
        "SELECT run_id, step, status, duration_ms, tokens, error_summary FROM trace ORDER BY id"
    ).fetchall()
    assert rows == [
        ("r1", "transcribe", "ok", 12, 0, None),
        ("r1", "score", "error", 5, None, "ValueError"),
    ]


def test_trace_never_holds_transcript_text(conn):
    repo.insert_call(conn, "c2", "calls/c2.wav")
    repo.insert_transcript(conn, "c2", {"turns": [{"text": SECRET_TEXT}]})
    # A failing step whose exception message quotes the transcript.
    repo.record_trace(
        conn,
        run_id="r2",
        call_id="c2",
        step="score",
        status="error",
        duration_ms=1,
        error=RuntimeError(f"bad output near: {SECRET_TEXT}"),
    )
    dump = conn.execute("SELECT row_to_json(t)::text FROM trace t").fetchall()
    assert dump and all("ZEBRA-QUOKKA" not in r[0] for r in dump)
    # Structurally: no column other than error_summary can carry free text.
    cols = {
        r[0]
        for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'trace'"
        )
    }
    assert cols == {
        "id", "run_id", "call_id", "step", "status",
        "duration_ms", "tokens", "dropped_items", "error_summary", "created_at",
    }  # fmt: skip


def test_usage_today_counts_model_calls_and_tokens(conn):
    from frisco.adapters.score_store import PostgresScoreStore

    store = PostgresScoreStore(conn)
    repo.record_trace(conn, run_id="r", step="model", status="ok", duration_ms=1, tokens=30)
    repo.record_trace(conn, run_id="r", step="model", status="error", duration_ms=1, tokens=5)
    repo.record_trace(conn, run_id="r", step="score", status="ok", duration_ms=1, tokens=999)
    assert store.usage_today() == (2, 35)
    conn.execute("UPDATE trace SET created_at = now() - interval '2 days'")
    assert store.usage_today() == (0, 0)


def test_get_call_date_reads_the_calls_row(conn):
    from frisco.adapters.score_store import PostgresScoreStore

    repo.insert_call(conn, "dated", "calls/dated.wav")
    repo.insert_call(conn, "undated", "calls/undated.wav")
    conn.execute("UPDATE calls SET call_date = '2026-12-01' WHERE call_id = 'dated'")
    store = PostgresScoreStore(conn)
    assert store.get_call_date("dated") == date(2026, 12, 1)
    assert store.get_call_date("undated") is None
    assert store.get_call_date("missing") is None


def test_a_rules_run_is_stored_as_rules_and_adds_no_model_usage(conn):
    from frisco.adapters.model.rules import RulesScorer
    from frisco.adapters.score_store import PostgresScoreStore
    from frisco.domain import load_rubric
    from frisco.stages.score import Caps, score_call

    rubric = load_rubric(Path(__file__).parents[2] / "config" / "rubrics" / "meddicc.toml")
    repo.insert_call(conn, "c3", "calls/c3.wav")
    repo.insert_transcript(conn, "c3", {"segments": []})
    store = PostgresScoreStore(conn)
    rules = RulesScorer(rubric)
    score_call(
        "c3",
        store=store,
        model=rules,
        fallback=rules,
        caps=Caps(0, 0),
        run_id="r3",
        scorer_name="rules",
    )
    assert conn.execute("SELECT scorer FROM scores").fetchall() == [("rules",)]
    assert store.usage_today() == (0, 0)
