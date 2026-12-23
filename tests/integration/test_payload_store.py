import psycopg

from frisco.adapters import repository as repo
from frisco.adapters.score_store import PostgresScoreStore


def _counts(conn) -> tuple[int, int]:
    return (
        conn.execute("SELECT count(*) FROM proposals").fetchone()[0],
        conn.execute("SELECT count(*) FROM slack_payloads").fetchone()[0],
    )


def test_payload_is_insert_if_absent_and_lives_in_the_proposals_transaction(conn, postgres_url):
    repo.insert_call(conn, "c1", "calls/c1.wav")
    with psycopg.connect(postgres_url) as other:  # one handler transaction, rolled back
        store = PostgresScoreStore(other)
        store.insert_proposal("c1", {"fields": {}})
        store.insert_payload("c1", {"blocks": []})
        other.rollback()
    assert _counts(conn) == (0, 0)
    with psycopg.connect(postgres_url) as other:  # committed together
        store = PostgresScoreStore(other)
        assert store.insert_proposal("c1", {"fields": {}}) is True
        assert store.insert_payload("c1", {"blocks": [1]}) is True
        assert store.insert_payload("c1", {"blocks": [2]}) is False
    assert _counts(conn) == (1, 1)
    assert repo.get_payload(conn, "c1") == {"blocks": [1]}  # first write wins
