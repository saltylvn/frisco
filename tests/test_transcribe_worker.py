"""The `frisco transcribe` worker (GH-316) with a fake broker, database and Whisper."""

import logging
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from frisco.adapters import db, queue, repository
from frisco.entrypoints.cli import main


class Store:
    """In-memory transcript store, with the score hand-off marker."""

    def __init__(self, events: list[str]) -> None:
        self.events, self.fail_mark = events, 0  # saved, publish, marked, ack: in order

    def get_audio_key(self, call_id):
        return f"calls/{call_id}.wav"

    def has_transcript(self, call_id):
        return "saved" in self.events

    def save_transcript(self, call_id, body):
        self.events.append("saved")
        return True

    def score_published(self, call_id):
        return "marked" in self.events

    def mark_score_published(self, call_id):
        if self.fail_mark:
            self.fail_mark -= 1
            raise RuntimeError("SECRET-TEXT")
        self.events.append("marked")


@pytest.fixture
def store(monkeypatch, caplog, broker, transcriber) -> Store:
    caplog.set_level(logging.NOTSET, logger="frisco")
    fake = Store(broker.events)
    monkeypatch.setenv("FRISCO_DATABASE_URL", "postgresql://u:p@localhost/db")
    monkeypatch.setattr(db, "connect", lambda: nullcontext(SimpleNamespace()))
    monkeypatch.setattr(repository, "PostgresTranscriptStore", lambda conn: fake)
    return fake


def _scored(broker) -> list[str]:
    return [call_id for name, call_id in broker.published if name == "frisco.score"]


def test_the_worker_saves_publishes_marks_then_acks_and_only_once(broker, store):
    queue.publish(broker, "transcribe", "c1")
    queue.publish(broker, "transcribe", "c1")
    store.events.clear()
    assert main(["transcribe", "--max-messages", "1"]) == 0
    assert store.events == ["saved", "publish", "marked", "ack"]
    assert len(broker.queues["frisco.transcribe"]) == 1
    assert main(["transcribe"]) == 0  # the redelivery after success
    assert _scored(broker) == ["c1"] and not broker.queues["frisco.transcribe"]


@pytest.mark.parametrize(("broken", "published"), [("publish", 1), ("mark", 2)])
def test_a_failed_hand_off_publishes_again(broker, store, transcriber, caplog, broken, published):
    queue.publish(broker, "transcribe", "c1")
    broker.fail_publish, store.fail_mark = broken == "publish", broken == "mark"
    assert main(["transcribe"]) == 0
    assert _scored(broker) == ["c1"] * published and "marked" in store.events
    assert transcriber.runs == 2  # left and right channel, once
    assert "SECRET-TEXT" not in caplog.text


def test_a_connection_lost_mid_transcription_keeps_the_transcript(
    broker, store, transcriber, monkeypatch, capsys
):
    monkeypatch.setattr(queue, "KEEPALIVE_SECONDS", 0.01)
    transcriber.seconds = 0.2
    queue.publish(broker, "transcribe", "c1")
    store.events.clear()
    broker.drop_on_heartbeat = True
    assert main(["transcribe"]) == 1
    assert store.events == ["saved"]  # committed before the worker gave up
    out = capsys.readouterr()
    assert "StreamLostError" in out.err and "SECRET-TEXT" not in out.out + out.err
    broker.drop_on_heartbeat = False
    assert main(["transcribe"]) == 0
    assert store.events == ["saved", "publish", "marked", "ack"]
    assert _scored(broker) == ["c1"] and transcriber.runs == 2


def test_the_one_shot_run_does_not_publish(broker, store, capsys):
    assert main(["transcribe", "c1"]) == 0
    assert "c1 transcribed" in capsys.readouterr().out
    assert store.events == ["saved"] and broker.published == []


def test_a_broker_that_cannot_be_reached_exits_2_without_its_url(store, monkeypatch, capsys):
    def fail():
        raise ValueError("amqp://u:S3CRETpw@h")

    monkeypatch.setattr(queue, "connect", fail)
    assert main(["transcribe"]) == 2
    err = capsys.readouterr().err
    assert "ValueError" in err and "S3CRETpw" not in err
