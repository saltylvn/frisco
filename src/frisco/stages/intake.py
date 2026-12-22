"""Intake stage: validate one uploaded call, store it, commit its row, then publish its id.

Order matters: the call row is committed before the queue message goes out, so a worker
can never get an id with no row. `published_at` records that the broker took the message;
a repeat of the same upload (same deal id and audio) finds the row and, if it was never
published, publishes it now. Nothing here logs the deal id, the audio or a query string.
"""

import hashlib
import io
import re
import uuid
import wave
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

from frisco.adapters.storage import Storage

DEAL_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
REQUIRED_RATE = 16000  # the Whisper adapter accepts nothing else
CALL_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")


class IntakeError(ValueError):
    """The upload is refused. `status` is the HTTP status; `message` is safe to show."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class PublishFailed(RuntimeError):
    """The call is saved but its queue message was not taken. A repeat upload recovers it."""


@dataclass(frozen=True)
class CallRecord:
    call_id: str
    published: bool
    call_date: date | None = None


class CallStore(Protocol):
    def find(self, deal_id: str, content_hash: str) -> CallRecord | None: ...

    def create(
        self,
        call_id: str,
        audio_key: str,
        deal_id: str,
        content_hash: str,
        call_date: date | None,
    ) -> CallRecord:
        """Insert-if-absent on (deal_id, content_hash); returns the row that exists."""
        ...

    def mark_published(self, call_id: str) -> None: ...


class Publisher(Protocol):
    def publish(self, call_id: str) -> None:
        """Publish the call id (ids only) to the first stage. Raises if not taken."""
        ...


@dataclass(frozen=True)
class Receipt:
    call_id: str
    created: bool  # False: this upload was a repeat of an earlier one


def validate_deal_id(value: str | None) -> str:
    if not value:
        raise IntakeError(400, "deal_id is required (query parameter)")
    if not DEAL_ID_PATTERN.fullmatch(value):
        raise IntakeError(400, "deal_id must be 1-64 letters, digits, '-' or '_'")
    return value


def parse_call_date(value: str | None, today: date) -> date | None:
    """Optional. Missing stays None: the date is never guessed from the upload time."""
    if value is None:
        return None
    if not CALL_DATE_PATTERN.fullmatch(value):
        raise IntakeError(400, "call_date must be an ISO date, YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise IntakeError(400, "call_date is not a real date") from None
    if parsed > today + timedelta(days=1):  # a day of slack for callers ahead of UTC
        raise IntakeError(400, "call_date cannot be in the future")
    return parsed


def check_wav(data: bytes, max_minutes: int) -> None:
    """Accept only a readable 16-bit stereo WAV no longer than `max_minutes`."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            frames = len(w.readframes(w.getnframes())) // max(channels * width, 1)
    except (wave.Error, EOFError):
        raise IntakeError(415, "the body is not a readable WAV file") from None
    if channels != 2:
        raise IntakeError(422, "the audio must be stereo (rep on the left, prospect on the right)")
    if width != 2:
        raise IntakeError(422, "the audio must be a 16-bit WAV")
    if rate != REQUIRED_RATE:
        raise IntakeError(422, "the audio must be sampled at 16 kHz (the transcriber needs it)")
    if frames == 0:
        raise IntakeError(422, "the WAV has no audio")
    if frames / rate > max_minutes * 60:
        raise IntakeError(413, f"the call is longer than {max_minutes} minutes")


def receive_call(
    data: bytes,
    *,
    deal_id: str | None,
    call_date: str | None,
    today: date,
    max_minutes: int,
    storage: Storage,
    store: CallStore,
    publisher: Publisher,
) -> Receipt:
    deal = validate_deal_id(deal_id)
    when = parse_call_date(call_date, today)
    check_wav(data, max_minutes)
    content_hash = hashlib.sha256(data).hexdigest()
    record = store.find(deal, content_hash)
    created = record is None
    if record is None:
        call_id = uuid.uuid4().hex  # server-generated: no user input reaches a path
        audio_key = f"calls/{call_id}.wav"
        storage.put(audio_key, data)
        record = store.create(call_id, audio_key, deal, content_hash, when)
        created = record.call_id == call_id  # False if a concurrent twin won the insert
    if when is not None and when != record.call_date:
        # A repeat never changes the stored row; an omitted date is a normal repeat.
        raise IntakeError(409, "this upload exists with a different call_date; it is not changed")
    if not record.published:
        try:
            publisher.publish(record.call_id)
        except Exception as exc:
            raise PublishFailed(type(exc).__name__) from None
        store.mark_published(record.call_id)
    return Receipt(call_id=record.call_id, created=created)
