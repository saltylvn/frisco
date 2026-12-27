"""Queue adapter against a real RabbitMQ (and Postgres) in Testcontainers.

No Docker: these skip with a reason; in CI (CI=true) a missing Docker is a failure.
"""

import os
import time
import warnings
from collections.abc import Iterator

import pika
import psycopg
import pytest

from frisco.adapters import queue as q
from frisco.adapters import repository as repo

# Pinned tag: tests must not drift with "latest". Keep in step with docker-compose.yml.
RABBITMQ_IMAGE = "rabbitmq:3.13.7-alpine"


def no_sleep(seconds: float) -> None:
    del seconds


@pytest.fixture(scope="session")
def rabbitmq_url() -> Iterator[str]:
    try:
        import docker

        docker.from_env().ping()
    except Exception:  # any failure means no usable Docker daemon
        reason = "Docker is not available; Testcontainers integration tests need it"
        if os.environ.get("CI") == "true":
            pytest.fail(reason + " (CI must run these tests, not skip them)")
        pytest.skip(reason)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        from testcontainers.community.rabbitmq import RabbitMqContainer

    with RabbitMqContainer(RABBITMQ_IMAGE) as rmq:
        params = rmq.get_connection_params()
        yield f"amqp://guest:guest@{params.host}:{params.port}/%2F"


@pytest.fixture
def channel(rabbitmq_url: str) -> Iterator[pika.adapters.blocking_connection.BlockingChannel]:
    connection = pika.BlockingConnection(pika.URLParameters(rabbitmq_url))
    ch = connection.channel()
    q.declare(ch)
    for stage in q.STAGES:
        ch.queue_purge(q.queue_name(stage))
        ch.queue_purge(q.dlq_name(stage))
    yield ch
    connection.close()


def _count(ch, queue: str) -> int:
    return ch.queue_declare(queue=queue, passive=True).method.message_count


def _wait_for_count(ch, queue: str, expected: int, timeout: float = 5.0) -> int:
    """Poll until the ready-message count equals `expected`; return the last count read.

    queue_declare(passive=True) counts only ready messages. After a requeueing nack, the
    broker can hand the message straight back to the still-active consumer, and it is
    unacked (not counted) until pika's cancel() rejects it again. The message is never
    lost; the count just settles a moment later. Callers still assert the final value, so
    a message that really goes missing still fails.
    """
    deadline = time.monotonic() + timeout
    count = _count(ch, queue)
    while count != expected and time.monotonic() < deadline:
        time.sleep(0.1)
        count = _count(ch, queue)
    return count


def test_declare_is_idempotent_and_creates_all_queues(channel):
    q.declare(channel)  # a second declare with the same arguments must not fail
    for stage in q.STAGES:
        assert _count(channel, q.queue_name(stage)) == 0
        assert _count(channel, q.dlq_name(stage)) == 0


def test_crash_before_ack_redelivers_and_an_idempotent_stage_does_not_duplicate(
    rabbitmq_url, postgres_url, conn, channel
):
    repo.insert_call(conn, "call-1", "audio/call-1.wav")
    q.publish(channel, "transcribe", "call-1")

    def stage(call_id: str) -> None:
        with psycopg.connect(postgres_url, autocommit=True) as c:
            repo.insert_transcript(c, call_id, {"segments": []})

    # Consumer 1 commits the row, then dies before the ack (its connection drops).
    crash_connection = pika.BlockingConnection(pika.URLParameters(rabbitmq_url))
    method, _props, _body = crash_connection.channel().basic_get(
        q.queue_name("transcribe"), auto_ack=False
    )
    assert method is not None
    stage("call-1")
    crash_connection.close()  # no ack: the broker requeues the message

    # Consumer 2 gets it again, the stage runs again, and nothing is duplicated.
    seen: list[str] = []

    def second(call_id: str) -> None:
        seen.append(call_id)
        stage(call_id)

    q.consume(channel, "transcribe", second, max_messages=1, inactivity_timeout=10)
    assert seen == ["call-1"]
    assert conn.execute("SELECT count(*) FROM transcripts").fetchone() == (1,)
    assert _count(channel, q.queue_name("transcribe")) == 0


def test_three_failures_dead_letter_then_replay_moves_the_message_back(channel):
    q.publish(channel, "score", "call-2")
    attempts: list[str] = []

    def always_fails(call_id: str) -> None:
        attempts.append(call_id)
        raise RuntimeError("always fails")

    q.consume(
        channel,
        "score",
        always_fails,
        max_messages=q.MAX_ATTEMPTS,
        inactivity_timeout=10,
        sleep=no_sleep,
    )
    assert len(attempts) == q.MAX_ATTEMPTS
    assert _count(channel, q.queue_name("score")) == 0
    assert _count(channel, q.dlq_name("score")) == 1

    assert q.replay(channel, "score") == 1
    assert _count(channel, q.dlq_name("score")) == 0
    assert _count(channel, q.queue_name("score")) == 1
    ok: list[str] = []
    q.consume(channel, "score", ok.append, max_messages=1, inactivity_timeout=10)
    assert ok == ["call-2"]


def test_deferred_message_stays_queued_and_the_worker_stops(channel):
    q.publish(channel, "score", "call-3")
    q.publish(channel, "score", "call-4")
    seen: list[str] = []

    def capped(call_id: str) -> q.HandlerResult:
        seen.append(call_id)
        return q.HandlerResult.DEFERRED

    assert q.consume(channel, "score", capped, inactivity_timeout=10) == 1
    assert seen == ["call-3"]  # the worker stopped; call-4 was never taken
    # both still queued (the requeued message may be briefly in flight, so wait for it)
    assert _wait_for_count(channel, q.queue_name("score"), 2) == 2
    assert _count(channel, q.dlq_name("score")) == 0  # not dead-lettered


def test_score_stage_at_the_cap_leaves_its_message_on_the_queue(channel):
    from frisco.entrypoints.cli import score_handler
    from frisco.stages.score import Caps, Usage

    class CappedStore:
        def usage_today(self) -> Usage:
            return Usage(calls=5, tokens=0)

        def record_trace(self, **kw) -> None:
            del kw

    def run(call_id: str) -> q.HandlerResult:
        return score_handler(
            call_id,
            store=CappedStore(),  # type: ignore[arg-type]
            model=None,  # type: ignore[arg-type]
            fallback=None,  # type: ignore[arg-type]
            caps=Caps(5, 1000),
        )

    q.publish(channel, "score", "call-5")
    assert q.consume(channel, "score", run, inactivity_timeout=10) == 1
    assert _wait_for_count(channel, q.queue_name("score"), 1) == 1
    assert _count(channel, q.dlq_name("score")) == 0


def test_heartbeats_are_kept_alive_while_slow_work_runs(rabbitmq_url):
    params = pika.URLParameters(rabbitmq_url)
    params.heartbeat = 2  # the broker drops a silent client after about twice this
    connection = pika.BlockingConnection(params)
    ch = connection.channel()
    q.declare(ch)
    assert q.run_keeping_alive(connection, lambda: time.sleep(8) or "done") == "done"
    q.publish(ch, "score", "call-6")  # raises if the broker had closed the connection
    ch.queue_purge(q.queue_name("score"))
    connection.close()
