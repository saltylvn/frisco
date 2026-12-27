"""Transcribe worker to score worker (GH-316) on real Postgres, with a fake broker."""

import psycopg

from frisco.adapters import queue
from frisco.adapters import repository as repo
from frisco.entrypoints.cli import main


def test_a_lost_marker_still_leaves_one_score_proposal_and_payload(
    conn, postgres_url, broker, transcriber, monkeypatch
):
    monkeypatch.setenv("FRISCO_DATABASE_URL", postgres_url)
    monkeypatch.setenv("FRISCO_SCORER", "rules")
    for cap in ("FRISCO_DAILY_MODEL_CALLS", "FRISCO_DAILY_MODEL_TOKENS"):
        monkeypatch.setenv(cap, "1")
    repo.insert_call(conn, "c1", "calls/c1.wav")
    mark = repo.mark_score_published
    failures = [True]

    def mark_once_broken(c, call_id):
        if failures:
            failures.pop()
            raise psycopg.OperationalError("marker write failed")
        mark(c, call_id)

    committed: list[bool] = []
    publish = broker.basic_publish

    def checking_publish(**kw):
        if kw["routing_key"] == "frisco.score":  # seen from another connection
            committed.append(repo.get_transcript(conn, "c1") is not None)
        publish(**kw)

    monkeypatch.setattr(repo, "mark_score_published", mark_once_broken)
    monkeypatch.setattr(broker, "basic_publish", checking_publish)
    queue.publish(broker, "transcribe", "c1")
    assert main(["transcribe"]) == 0
    assert committed == [True, True]
    assert len(broker.queues["frisco.score"]) == 2  # the duplicate
    assert repo.is_score_published(conn, "c1")
    assert main(["score"]) == 0
    assert not broker.queues["frisco.score"]
    for table in ("transcripts", "scores", "proposals", "slack_payloads"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)
