from datetime import date

import psycopg
import pytest

from frisco.adapters.repository import PostgresIntakeStore
from frisco.stages.intake import CallRecord, IntakeError, receive_call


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


class _Sink:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def put(self, key, data):
        pass

    def publish(self, call_id):
        self.sent.append(call_id)


def _upload(store, sink, data, call_date):
    return receive_call(
        data,
        deal_id="D1",
        call_date=call_date,
        today=date(2026, 12, 22),
        max_minutes=60,
        storage=sink,
        store=store,
        publisher=sink,
    )


def test_a_conflicting_call_date_is_a_409_and_the_row_is_unchanged(conn, postgres_url, make_wav):
    store = PostgresIntakeStore(lambda: psycopg.connect(postgres_url))
    sink = _Sink()
    data = make_wav()
    first = _upload(store, sink, data, None)  # stored with no date
    with pytest.raises(IntakeError) as err:
        _upload(store, sink, data, "2026-12-01")  # adding a date: conflict
    assert err.value.status == 409
    row = conn.execute("SELECT call_date FROM calls WHERE call_id = %s", (first.call_id,))
    assert row.fetchone()[0] is None
    other = make_wav(tag=2)
    dated = _upload(store, sink, other, "2026-12-01")
    with pytest.raises(IntakeError) as err2:
        _upload(store, sink, other, "2026-12-02")  # a different date: conflict
    assert err2.value.status == 409
    row = conn.execute("SELECT call_date FROM calls WHERE call_id = %s", (dated.call_id,))
    assert row.fetchone()[0] == date(2026, 12, 1)
    assert _upload(store, sink, other, None).call_id == dated.call_id  # omitted: a normal repeat
