"""Unit tests for the queue adapter's delivery logic, against a recording fake channel.
The real broker is covered by tests/integration/test_rabbitmq.py."""

import json
from types import SimpleNamespace
from typing import Any

import pika
import pytest

from frisco.adapters import queue as q


class FakeChannel:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.published: list[dict[str, Any]] = []

    def exchange_declare(self, **kw: Any) -> None:
        self.calls.append(("exchange_declare", kw))

    def queue_declare(self, **kw: Any) -> None:
        self.calls.append(("queue_declare", kw))

    def queue_bind(self, **kw: Any) -> None:
        self.calls.append(("queue_bind", kw))

    def confirm_delivery(self) -> None:
        self.calls.append(("confirm_delivery", None))

    def basic_publish(self, **kw: Any) -> None:
        self.published.append(kw)
        self.calls.append(("publish", kw))

    def basic_ack(self, delivery_tag: int) -> None:
        self.calls.append(("ack", delivery_tag))

    def basic_nack(self, delivery_tag: int, requeue: bool) -> None:
        self.calls.append(("nack", (delivery_tag, requeue)))

    def names(self) -> list[str]:
        return [name for name, _ in self.calls if name != "confirm_delivery"]


def delivery(call_id: str = "call-1", attempt: int | None = None, body: bytes | None = None):
    method = SimpleNamespace(delivery_tag=7)
    headers = {q.ATTEMPT_HEADER: attempt} if attempt is not None else {}
    props = pika.BasicProperties(headers=headers)
    return method, props, body if body is not None else json.dumps({"call_id": call_id}).encode()


def no_sleep(seconds: float) -> None:
    del seconds


def boom(call_id: str) -> None:
    raise RuntimeError("ZEBRA-QUOKKA transcript text")


def test_declare_makes_a_queue_and_a_dead_letter_queue_per_stage():
    ch = FakeChannel()
    q.declare(ch)  # type: ignore[arg-type]
    declared = {c["queue"]: c for n, c in ch.calls if n == "queue_declare"}
    assert set(declared) == {
        "frisco.transcribe",
        "frisco.score",
        "frisco.transcribe.dlq",
        "frisco.score.dlq",
    }
    for stage in q.STAGES:
        main = declared[f"frisco.{stage}"]
        assert main["durable"] is True
        assert main["arguments"]["x-dead-letter-exchange"] == q.DEAD_LETTER_EXCHANGE
        assert main["arguments"]["x-dead-letter-routing-key"] == f"frisco.{stage}"
        assert declared[f"frisco.{stage}.dlq"]["durable"] is True


def test_declare_turns_on_publisher_confirms():
    ch = FakeChannel()
    q.declare(ch)  # type: ignore[arg-type]
    assert "confirm_delivery" in [n for n, _ in ch.calls]


def test_publish_carries_only_the_call_id_persistently_with_confirm():
    ch = FakeChannel()
    q.publish(ch, "score", "call-9")  # type: ignore[arg-type]
    (msg,) = ch.published
    assert json.loads(msg["body"]) == {"call_id": "call-9"}
    assert msg["routing_key"] == "frisco.score"
    assert msg["properties"].delivery_mode == 2
    assert msg["properties"].headers[q.ATTEMPT_HEADER] == 1
    assert msg["mandatory"] is True


def test_publish_rejects_an_unknown_stage():
    with pytest.raises(ValueError):
        q.publish(FakeChannel(), "nope", "call-1")  # type: ignore[arg-type]


def test_ack_happens_after_the_handler_returns():
    ch = FakeChannel()
    seen: list[bool] = []

    def handler(call_id: str) -> None:
        seen.append("ack" in ch.names())

    q.handle_delivery(ch, "score", handler, *delivery(), sleep=no_sleep)  # type: ignore[arg-type]
    assert seen == [False]
    assert ch.names() == ["ack"]


def test_failure_republishes_with_next_attempt_after_backoff_then_acks():
    ch = FakeChannel()
    slept: list[float] = []
    q.handle_delivery(ch, "score", boom, *delivery(attempt=1), sleep=slept.append)  # type: ignore[arg-type]
    assert slept == [q.BACKOFF_SECONDS[0]]
    # The confirmed republish comes before the ack: a crash in between duplicates the
    # message (safe, stages are idempotent) rather than losing it.
    assert ch.names() == ["publish", "ack"]
    assert ch.published[0]["properties"].headers[q.ATTEMPT_HEADER] == 2


def test_final_failure_dead_letters_instead_of_retrying():
    ch = FakeChannel()
    q.handle_delivery(ch, "score", boom, *delivery(attempt=q.MAX_ATTEMPTS), sleep=no_sleep)  # type: ignore[arg-type]
    assert ch.calls == [("nack", (7, False))]  # requeue=False routes to the dead-letter exchange


def defers(call_id: str) -> q.HandlerResult:
    return q.HandlerResult.DEFERRED


def test_deferred_nacks_with_requeue_and_neither_acks_nor_republishes_nor_dead_letters():
    ch = FakeChannel()
    result = q.handle_delivery(ch, "score", defers, *delivery(attempt=2), sleep=no_sleep)  # type: ignore[arg-type]
    assert result is q.HandlerResult.DEFERRED
    assert ch.calls == [("nack", (7, True))]  # back on the queue, attempt header untouched
    assert ch.published == []


def test_done_and_none_results_ack_and_report_done():
    for handler in (lambda _id: None, lambda _id: q.HandlerResult.DONE):
        ch = FakeChannel()
        result = q.handle_delivery(ch, "score", handler, *delivery(), sleep=no_sleep)  # type: ignore[arg-type]
        assert result is q.HandlerResult.DONE
        assert ch.names() == ["ack"]


def test_consume_stops_after_a_deferral_and_leaves_the_rest_queued():
    ch = FakeChannel()
    ch.consumed = [delivery("a"), delivery("b")]  # type: ignore[attr-defined]
    ch.consume = lambda queue, inactivity_timeout=None: iter(ch.consumed)  # type: ignore[attr-defined]
    ch.basic_qos = lambda prefetch_count: None  # type: ignore[attr-defined]
    ch.cancel = lambda: ch.calls.append(("cancel", None))  # type: ignore[attr-defined]
    seen: list[str] = []

    def handler(call_id: str) -> q.HandlerResult:
        seen.append(call_id)
        return q.HandlerResult.DEFERRED

    assert q.consume(ch, "score", handler, sleep=no_sleep) == 1  # type: ignore[arg-type]
    assert seen == ["a"]
    assert ch.names() == ["nack", "cancel"]


def test_missing_attempt_header_counts_as_first_attempt():
    ch = FakeChannel()
    q.handle_delivery(ch, "score", boom, *delivery(), sleep=no_sleep)  # type: ignore[arg-type]
    assert ch.published[0]["properties"].headers[q.ATTEMPT_HEADER] == 2


@pytest.mark.parametrize(
    "body", [b"not json", b'{"call_id": ""}', b'{"call_id": "a", "text": "x"}', b"[]"]
)
def test_malformed_message_is_dead_lettered_without_calling_the_handler(body):
    ch = FakeChannel()
    called: list[str] = []
    q.handle_delivery(ch, "score", called.append, *delivery(body=body), sleep=no_sleep)  # type: ignore[arg-type]
    assert called == []
    assert ch.names() == ["nack"]


def test_failure_log_names_the_error_type_but_never_its_message(caplog):
    ch = FakeChannel()
    with caplog.at_level("DEBUG"):
        q.handle_delivery(ch, "score", boom, *delivery(), sleep=no_sleep)  # type: ignore[arg-type]
    assert "RuntimeError" in caplog.text
    assert "ZEBRA" not in caplog.text


def test_replay_moves_every_dead_letter_back_with_attempt_reset():
    ch = FakeChannel()
    dead = [
        (SimpleNamespace(delivery_tag=i), None, json.dumps({"call_id": f"c{i}"}).encode())
        for i in (1, 2)
    ]

    def basic_get(queue: str, auto_ack: bool = False):
        assert queue == "frisco.score.dlq"
        return dead.pop(0) if dead else (None, None, None)

    ch.basic_get = basic_get  # type: ignore[attr-defined]
    assert q.replay(ch, "score") == 2  # type: ignore[arg-type]
    assert ch.names() == ["publish", "ack", "publish", "ack"]
    assert [m["properties"].headers[q.ATTEMPT_HEADER] for m in ch.published] == [1, 1]


def test_rabbitmq_url_comes_from_env_and_the_error_names_only_the_variable(monkeypatch):
    monkeypatch.delenv(q.RABBITMQ_URL_ENV, raising=False)
    with pytest.raises(q.MissingRabbitUrl) as exc:
        q.rabbitmq_url()
    assert q.RABBITMQ_URL_ENV in str(exc.value)


def test_publish_call_sends_one_id_only_message_and_closes(monkeypatch):
    ch = FakeChannel()
    closed = []

    class Conn:
        def channel(self):
            return ch

        def close(self):
            closed.append(True)

    monkeypatch.setattr(q, "connect", lambda url=None: Conn())
    q.publish_call("c1")
    assert [p["routing_key"] for p in ch.published] == ["frisco.transcribe"]
    assert json.loads(ch.published[0]["body"]) == {"call_id": "c1"}
    assert closed == [True]
