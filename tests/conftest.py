import io
import json
import time
import wave
from collections import defaultdict
from collections.abc import Callable
from types import SimpleNamespace

import pika
import pytest

from frisco.adapters import queue as q
from frisco.adapters import whisper
from frisco.adapters.storage import LocalFolderStorage
from frisco.domain import Segment


@pytest.fixture
def make_wav() -> Callable[..., bytes]:
    """Build a tiny synthetic WAV (silence plus a marker sample). No real audio anywhere."""

    def build(
        *, channels: int = 2, width: int = 2, rate: int = 16000, seconds: float = 0.1, tag: int = 1
    ) -> bytes:
        frame = tag.to_bytes(width, "little", signed=True) * channels
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(width)
            w.setframerate(rate)
            w.writeframes(frame * int(rate * seconds))
        return buf.getvalue()

    return build


class FakeBroker:
    """One pika connection and channel in memory; unacked messages requeue on close."""

    def __init__(self) -> None:
        self.queues: dict[str, list[tuple]] = defaultdict(list)
        self.unacked: dict[int, tuple[str, tuple]] = {}
        self.published: list[tuple[str, str]] = []  # (queue, call_id), in order
        self.events: list[str] = []
        self.fail_publish = self._tag = 0
        self.dropped = self.drop_on_heartbeat = False
        self.is_open = True
        self.connection = self

    def channel(self):
        self.is_open, self.dropped = True, False
        return self

    def _ignore(self, **kw) -> None: ...

    confirm_delivery = exchange_declare = queue_declare = _ignore
    queue_bind = basic_qos = cancel = _ignore

    def basic_publish(self, *, routing_key, body, properties, **kw) -> None:
        if self.dropped or self.fail_publish:
            self.fail_publish = max(self.fail_publish - 1, 0)
            raise pika.exceptions.AMQPError("publish not taken")
        self.published.append((routing_key, json.loads(body)["call_id"]))
        self.queues[routing_key].append((properties, body))
        self.events.append("publish")

    def consume(self, queue, inactivity_timeout=None):
        while self.queues[queue]:
            self._tag += 1
            self.unacked[self._tag] = (queue, self.queues[queue].pop(0))
            props, body = self.unacked[self._tag][1]
            yield SimpleNamespace(delivery_tag=self._tag), props, body

    def basic_ack(self, delivery_tag) -> None:
        del self.unacked[delivery_tag]
        self.events.append("ack")

    def sleep(self, seconds) -> None:
        if self.dropped:
            raise pika.exceptions.StreamLostError("connection lost")

    def process_data_events(self, time_limit=0) -> None:
        self.dropped = self.dropped or self.drop_on_heartbeat
        self.sleep(0)

    def close(self) -> None:
        self.is_open = False
        for queue, message in self.unacked.values():
            self.queues[queue].insert(0, message)
        self.unacked.clear()


class FakeTranscriber:
    """Canned text per channel; `seconds` makes it slow enough to need heartbeats."""

    runs, seconds = 0, 0.0

    def transcribe(self, mono_wav: bytes) -> list[Segment]:
        self.runs += 1
        time.sleep(self.seconds)
        return [Segment(start=0, end=1, text="SECRET-TEXT we must decide by Friday.")]


@pytest.fixture
def broker(monkeypatch) -> FakeBroker:
    fake = FakeBroker()
    monkeypatch.setattr(q, "connect", lambda url=None: fake)
    monkeypatch.setenv(q.RABBITMQ_URL_ENV, "amqp://guest:guest@localhost/")
    return fake


@pytest.fixture
def transcriber(monkeypatch, tmp_path, make_wav) -> FakeTranscriber:
    """Fake Whisper plus a storage root holding call c1's audio."""
    fake = FakeTranscriber()
    monkeypatch.setattr(whisper, "FasterWhisperTranscriber", lambda model_dir=None: fake)
    monkeypatch.setenv("FRISCO_STORAGE_ROOT", str(tmp_path))
    LocalFolderStorage(tmp_path).put("calls/c1.wav", make_wav())
    return fake
