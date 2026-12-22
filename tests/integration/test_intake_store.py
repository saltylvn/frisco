from datetime import date

import psycopg

from frisco.adapters.repository import PostgresIntakeStore
from frisco.stages.intake import CallRecord


def test_intake_store_is_idempotent_and_tracks_publishing(conn, postgres_url):
    store = PostgresIntakeStore(lambda: psycopg.connect(postgres_url))
    assert store.find("D1", "h1") is None
    first = store.create("c1", "calls/c1.wav", "D1", "h1", date(2026, 12, 1))
    assert first == CallRecord("c1", False, date(2026, 12, 1))
    twin = store.create("c2", "calls/c2.wav", "D1", "h1", None)  # same upload, lost the race
    assert twin.call_id == "c1"
    assert store.create("c3", "calls/c3.wav", "D2", "h1", None).call_id == "c3"
    store.mark_published("c1")
    assert store.find("D1", "h1") == CallRecord("c1", True, date(2026, 12, 1))
    row = conn.execute("SELECT call_date FROM calls WHERE call_id = 'c1'").fetchone()
    assert row[0] == date(2026, 12, 1)
    assert conn.execute("SELECT count(*) FROM calls").fetchone()[0] == 2
