"""RabbitMQ adapter (pika, sync): one queue per stage, each with a dead-letter queue.

Rules (CLAUDE.md): messages carry ids only; ack only after the handler has committed;
every stage is idempotent, so a redelivery is harmless. The handler owns the commit: when
it returns, the result is durable, and only then do we ack. A crash before the ack makes
the broker redeliver.

Failures: the handler's exception is retried up to MAX_ATTEMPTS total attempts with
backoff (republish with an attempt header, then ack the original), then the message is
rejected without requeue so the broker dead-letters it. Exception text is never logged,
because it could contain transcript text.

Deferral: a handler may return HandlerResult.DEFERRED (the score stage at its daily cap).
The message is nacked with requeue, so it stays queued with its attempt count untouched,
and the consumer stops. It is neither acked nor retried nor dead-lettered.
"""

import logging
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from enum import StrEnum
from typing import Any, Literal

import pika
from pika.adapters.blocking_connection import BlockingChannel
from pydantic import BaseModel, ConfigDict, Field, ValidationError

log = logging.getLogger(__name__)

Stage = Literal["transcribe", "score"]
STAGES: tuple[Stage, ...] = ("transcribe", "score")
RABBITMQ_URL_ENV = "FRISCO_RABBITMQ_URL"
DEAD_LETTER_EXCHANGE = "frisco.dlx"
ATTEMPT_HEADER = "x-frisco-attempt"
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (1.0, 4.0)  # wait before attempt 2, before attempt 3
KEEPALIVE_SECONDS = 1.0


class HandlerResult(StrEnum):
    DONE = "done"
    DEFERRED = "deferred"  # not now: keep the message queued and stop consuming


Handler = Callable[[str], HandlerResult | None]  # None means DONE
Sleep = Callable[[float], None]


class MissingRabbitUrl(RuntimeError):
    """The connection string env var is not set. Never includes the value."""


class StageMessage(BaseModel):
    """The only thing a queue carries: the call id."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    call_id: str = Field(min_length=1)


def rabbitmq_url() -> str:
    url = os.environ.get(RABBITMQ_URL_ENV)
    if not url:
        raise MissingRabbitUrl(f"{RABBITMQ_URL_ENV} is not set")
    return url


def connect(url: str | None = None) -> pika.BlockingConnection:
    return pika.BlockingConnection(pika.URLParameters(url or rabbitmq_url()))


def run_keeping_alive[T](connection: pika.BlockingConnection, work: Callable[[], T]) -> T:
    """Run `work` in a thread while this thread, which owns the connection, keeps answering
    heartbeats. `work` must not touch pika. If the connection drops, this waits for `work`
    (so what it commits is kept), then raises. consumer_timeout still applies."""
    with ThreadPoolExecutor(max_workers=1) as pool:  # leaving the block waits for `work`
        future = pool.submit(work)
        while not wait([future], timeout=KEEPALIVE_SECONDS).done:
            connection.process_data_events(time_limit=0)
    return future.result()


def queue_name(stage: str) -> str:
    return f"frisco.{stage}"


def dlq_name(stage: str) -> str:
    return f"frisco.{stage}.dlq"


def _check_stage(stage: str) -> None:
    if stage not in STAGES:
        raise ValueError(f"unknown stage: {stage!r}")


def declare(ch: BlockingChannel) -> None:
    """Prepare a channel: publisher confirms on (so publish raises if the broker does not
    take a message), the dead-letter exchange, and per stage the queue and its dead-letter
    queue. Idempotent: redeclaring with the same arguments is a no-op. Call once per
    channel before publish, consume or replay."""
    ch.confirm_delivery()
    ch.exchange_declare(exchange=DEAD_LETTER_EXCHANGE, exchange_type="direct", durable=True)
    for stage in STAGES:
        ch.queue_declare(queue=dlq_name(stage), durable=True)
        ch.queue_bind(
            queue=dlq_name(stage), exchange=DEAD_LETTER_EXCHANGE, routing_key=queue_name(stage)
        )
        ch.queue_declare(
            queue=queue_name(stage),
            durable=True,
            arguments={
                "x-dead-letter-exchange": DEAD_LETTER_EXCHANGE,
                "x-dead-letter-routing-key": queue_name(stage),
            },
        )


def publish(ch: BlockingChannel, stage: str, call_id: str, attempt: int = 1) -> None:
    """Publish an id-only message: persistent and mandatory; with the confirms `declare`
    enabled it raises if the broker cannot route or take it."""
    _check_stage(stage)
    ch.basic_publish(
        exchange="",
        routing_key=queue_name(stage),
        body=StageMessage(call_id=call_id).model_dump_json().encode(),
        properties=pika.BasicProperties(
            delivery_mode=2,
            content_type="application/json",
            headers={ATTEMPT_HEADER: attempt},
        ),
        mandatory=True,
    )


def publish_call(call_id: str, url: str | None = None) -> None:
    """Intake's publisher: one confirmed id-only message to the transcribe queue. Raises
    if the broker cannot be reached or does not take it."""
    connection = connect(url)
    try:
        ch = connection.channel()
        declare(ch)
        publish(ch, "transcribe", call_id)
    finally:
        connection.close()


def _attempt(props: Any) -> int:
    value = (getattr(props, "headers", None) or {}).get(ATTEMPT_HEADER, 1)
    return value if isinstance(value, int) and value >= 1 else 1


def handle_delivery(
    ch: BlockingChannel,
    stage: str,
    handler: Handler,
    method: Any,
    props: Any,
    body: bytes,
    *,
    sleep: Sleep | None = None,
) -> HandlerResult:
    """Process one delivery: ack after the handler commits, retry with backoff, then
    dead-letter; a DEFERRED result requeues the message untouched. Anything that raises
    here leaves the message unacked (the broker redelivers)."""
    try:
        call_id = StageMessage.model_validate_json(body).call_id
    except ValidationError:
        log.error("queue %s: malformed message, dead-lettering", stage)
        ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        return HandlerResult.DONE
    attempt = _attempt(props)
    try:
        result = handler(call_id)
    except Exception as exc:  # any stage failure is retried; log the type only
        log.warning(
            "queue %s: call %s attempt %d/%d failed: %s",
            stage,
            call_id,
            attempt,
            MAX_ATTEMPTS,
            type(exc).__name__,
        )
        if attempt >= MAX_ATTEMPTS:
            ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
            return HandlerResult.DONE
        wait = BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)]
        (sleep or ch.connection.sleep)(wait)  # connection.sleep keeps heartbeats alive
        # Confirmed republish first, then ack: a crash in between duplicates, never loses.
        publish(ch, stage, call_id, attempt + 1)
        ch.basic_ack(delivery_tag=method.delivery_tag)
        return HandlerResult.DONE
    if result is HandlerResult.DEFERRED:
        ch.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
        return HandlerResult.DEFERRED
    ch.basic_ack(delivery_tag=method.delivery_tag)
    return HandlerResult.DONE


def consume(
    ch: BlockingChannel,
    stage: str,
    handler: Handler,
    *,
    max_messages: int | None = None,
    inactivity_timeout: float | None = None,
    sleep: Sleep | None = None,
) -> int:
    """Consume one stage queue with prefetch 1. Stops after `max_messages` deliveries
    (a KEDA Job passes 1) or when idle for `inactivity_timeout` seconds. Returns the
    number of deliveries handled. Stops at the first deferral, leaving the message queued."""
    _check_stage(stage)
    ch.basic_qos(prefetch_count=1)
    handled = 0
    try:
        for method, props, body in ch.consume(
            queue_name(stage), inactivity_timeout=inactivity_timeout
        ):
            if method is None:  # idle timeout
                break
            result = handle_delivery(ch, stage, handler, method, props, body, sleep=sleep)
            handled += 1
            if result is HandlerResult.DEFERRED:
                break
            if max_messages is not None and handled >= max_messages:
                break
    finally:
        ch.cancel()
    return handled


def replay(ch: BlockingChannel, stage: str) -> int:
    """Move every dead-lettered message of a stage back to its queue with a fresh attempt
    count. Publish (confirmed) before ack, so a crash duplicates rather than loses."""
    _check_stage(stage)
    moved = 0
    while True:
        method, _props, body = ch.basic_get(dlq_name(stage), auto_ack=False)
        if method is None:
            return moved
        publish(ch, stage, StageMessage.model_validate_json(body).call_id)
        ch.basic_ack(delivery_tag=method.delivery_tag)
        moved += 1


def replay_dead_letters(stage: str, url: str | None = None) -> int:
    """`frisco replay <stage>`: returns the number of messages moved back."""
    connection = connect(url)
    try:
        ch = connection.channel()
        declare(ch)
        return replay(ch, stage)
    finally:
        connection.close()
